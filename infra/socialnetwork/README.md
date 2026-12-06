# SocialNetwork application fixture

[source.lock.json](source.lock.json) fixes the upstream Git revision, chart, chart hash and four packaged dependency hashes. [images.lock.json](images.lock.json) records immutable digests and consumer identities. [prepare.sh](prepare.sh) and [check-source.py](check-source.py) describe acquisition and verification. [Helm](install-helm.sh) and [crane](install-crane.sh) have pinned installers. Application source, tool binaries, images and packaged charts are acquired separately.

[fixture.py](fixture.py), the [pod policy patch](pod-policy.patch) and [reset.sh](reset.sh) are historical trusted application/control code. Live resets require private bindings. No fresh cluster or application run was performed for this candidate.
