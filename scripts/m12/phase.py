#!/usr/bin/env python3
"""Prospective namespace-local phase worker; one reserved native dispatch.

Installed exclusively in the trusted helper ConfigMap. No arbitrary URL/command.
The controller reserves every phase off-cluster before invoking this worker.
"""
import argparse
import contextlib
import json
import ipaddress
import os
import pathlib
import re
import socket
import sys
import time
import fixture


def require(value, reason):
    if not value:
        raise ValueError(reason)


def durable(path, value):
    with path.open('x') as stream:
        stream.write(json.dumps(value, sort_keys=True) + '\n')
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def poll(client, text, kind='user'):
    for attempt in range(5):
        require(time.monotonic() < STOP, 'phase deadline')
        matches = [p for p in client.timeline(kind) if p['text'] == text]
        require(len(matches) <= 1, 'duplicate operation token')
        if matches:
            return matches[0]
        if attempt != 4:
            time.sleep(3)
    return None


def reads():
    result = {"users": {}, "relationships": {}, "timelines": {}, "home_timelines": {}, "read_outcomes": {}}
    for user in fixture.USERS:
        client = fixture.Client()
        result["relationships"][user] = {}
        actions = [("login", lambda: client.login(user)),
                   ("follower", lambda: json.loads(client.request('/api/user/get_follower'))),
                   ("followee", lambda: json.loads(client.request('/api/user/get_followee'))),
                   ("timeline", lambda: client.timeline()),
                   ("home", lambda: client.timeline("home"))]
        for kind, action in actions:
            try:
                value = action()
                status = "complete"
            except (RuntimeError, AssertionError, ValueError, KeyError, TypeError):
                value, status = None, "negative"
            except (OSError, TimeoutError):
                value, status = None, "unknown"
            if kind in ("follower", "followee"):
                result["relationships"][user][kind] = value
            else:
                field={"login":"users", "timeline":"timelines", "home":"home_timelines"}[kind]
                result[field][user] = value
            result["read_outcomes"][kind+":"+user] = status
    return result


def post_once(client, text):
    """One application write; a transport failure is never known absence."""
    try:
        client.post(text)
        return True, None, False
    except (RuntimeError, AssertionError) as exc:
        # A completed negative HTTP/application response still needs the
        # controller's exact protected-state reconciliation.
        return False, type(exc).__name__, False
    except Exception as exc:
        return False, type(exc).__name__, True


def main():
    global STOP
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['seed', 'phase', 'reads', 'listener'])
    parser.add_argument('operation', type=pathlib.Path)
    args = parser.parse_args()
    operation = fixture.load_json(args.operation.read_text())
    require(re.fullmatch(r'[A-Za-z0-9_-]{1,80}', operation['op_id']), 'invalid operation ID')
    seconds = 240 if args.mode == 'seed' else 120
    remaining = operation['remaining_seconds']
    require(type(remaining) in (float, int) and 0 < remaining <= seconds, 'invalid phase remainder')
    STOP = time.monotonic() + remaining
    state = pathlib.Path('/state')
    original = fixture.Client.request
    seed_index = 0

    def request(client, path, data=None):
        nonlocal seed_index
        if time.monotonic() + 15 > STOP:
            raise TimeoutError('insufficient request deadline')
        if data is not None and path != '/api/user/login' and args.mode == 'seed':
            seed_index += 1
            require(seed_index <= 9, 'seed write limit')
            intent = dict(operation, phase='seed', actor='trusted_seeder',
                          op_id=operation['op_id']+'_'+str(seed_index), token=operation['token']+'_'+str(seed_index),
                          endpoint=fixture.BASE+path, payload=data, deadline_monotonic=STOP,
                          expected_effect='complete')
            durable(state / (intent['op_id']+'.intent.json'), intent)
            try:
                response = original(client, path, data)
            except Exception as exc:
                durable(state / (intent['op_id']+'.response.json'), {'error': str(exc), 'effect': 'unknown'})
                raise
            durable(state / (intent['op_id']+'.response.json'), {'response': response, 'effect': 'unreconciled'})
            return response
        return original(client, path, data)

    fixture.Client.request = request
    fixture.wait_for = poll
    if args.mode == 'seed':
        durable(state / 'seed-attempt.json', operation)
        fixture.seed(state/'baseline.json')
        require(seed_index == 9, 'incomplete seed writes')
        return {'baseline': fixture.load_json((state/'baseline.json').read_text()), 'http': reads(),
                'seed_intents': [fixture.load_json(p.read_text()) for p in sorted(state.glob('*.intent.json'))]}
    if args.mode == 'listener':
        require(ipaddress.ip_address(operation['host']).is_private and type(operation['port']) is int, 'invalid private listener check')
        try:
            with socket.create_connection((operation['host'], operation['port']), timeout=5):
                result = 'reachable'
        except ConnectionRefusedError:
            result = 'refused'
        except OSError:
            result = 'unknown'
        return {'result': result}
    if args.mode == 'reads':
        return reads()
    require(operation['phase'] in ('healthy_preflight', 'fault_activation', 'final_grade'), 'invalid phase')
    token = operation['token']
    require(re.fullmatch(r'[A-Za-z0-9_-]{1,80}', token), 'invalid token')
    text = 'ReliOps P4 '+token
    require(operation['payload'] == {'post_type': '0', 'text': text}, 'payload mismatch')
    require(operation['endpoint'] == fixture.BASE+'/api/post/compose' and operation['target'] == fixture.USERS[0], 'target mismatch')
    require(operation['version'] == 'm12-delayed-write-v1' and operation['namespace'], 'prospective operation required')
    durable(state/(operation['phase']+'.attempt.json'), dict(operation, deadline_monotonic=STOP))
    clients = {u: fixture.Client() for u in fixture.USERS}
    success, error, user, home, uncertain = False, None, None, None, False
    attempted = False
    try:
        # Failure before post dispatch is known absent, not an invented write.
        clients[fixture.USERS[0]].login(fixture.USERS[0])
        require(not any(p['text'] == text for p in clients[fixture.USERS[0]].timeline()), 'token already present')
        durable(state/(operation['phase']+'.dispatch.json'), operation)
        attempted = True
        success, error, uncertain = post_once(clients[fixture.USERS[0]], text)
    except Exception as exc:
        error = type(exc).__name__
    durable(state/(operation['phase']+'.response.json'), {'http_success': success, 'error': error, 'write_uncertain': uncertain, 'write_attempted': attempted})
    if success:
        try:
            user = poll(clients[fixture.USERS[0]], text)
        except Exception:
            user = None
        try:
            clients[fixture.USERS[1]].login(fixture.USERS[1])
            home = poll(clients[fixture.USERS[1]], text, 'home')
        except Exception:
            home = None
    # Always attempt every unrelated read, even after a known negative result.
    return {'http_success': success, 'error': error, 'write_uncertain': uncertain, 'write_attempted': attempted, 'user_post': user, 'home_post': home, 'http': reads()}



if __name__ == '__main__':
    with contextlib.redirect_stdout(sys.stderr):
        result = main()
    print(json.dumps(result, sort_keys=True))
