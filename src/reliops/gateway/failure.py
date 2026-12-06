"""Safe exception causes: retain type/status/stack, never arguments or HTTP data."""
import traceback


def exception_record(exc):
    seen = set()
    def record(error):
        if error is None or id(error) in seen:
            return None
        seen.add(id(error))
        status = getattr(error, 'status', None)
        return {'type': type(error).__name__,
                'status': status if type(status) is int else None,
                'frames': [{'file': f.filename, 'line': f.lineno, 'function': f.name}
                           for f in traceback.extract_tb(error.__traceback__)],
                'cause': record(error.__cause__),
                'context': record(error.__context__),
                'context_suppressed': bool(error.__suppress_context__),
                'arguments_and_http_content': 'omitted to protect credentials'}
    return record(exc)
