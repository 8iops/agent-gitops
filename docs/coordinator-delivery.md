# Direct handoffs

The product userhub-tools process polls every five minutes while idle.
Project a trusted Secret into CENTURION_DELIVERY_JSON on the assigned worker only.
Leave it unset to disable sending. Never source it from a checkout, issue, thread or model.
Use a JSON object keyed by stable route ID. Each envelope contains agent (exact Centurion),
channel (github, email or a2a), event (stable reference), target, body, sha256
(lowercase hex of UTF-8 body), and expires (Unix seconds). Use a sanitized summary.
A route and event bind one target and body on one worker. Never move a pending event to another worker.
See the three coord adapter tests for target schemas. GitHub comments are visible to repository readers.

The device volume retains only hashes, channel, reservation time and result in delivery.sqlite.
After an ambiguous send inspect the provider before authorizing a new event. Even a hold is
terminal for that key. A GitHub comment is read back, mail submission does not prove delivery,
and an inbox acknowledgement does not prove task completion. No channel fallback.
