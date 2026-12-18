# XAC Permission Lab

A single-file Python 3 simulator for exploring SharePoint-style permission scopes. Start with `python3 simulator.py`. It opens a loopback URL in your browser. Ctrl-C stops it. Documents, edits and audit events live in memory. Restarting discards changes.

## First experiment

Open Protocol.txt as Owner. Researchers and Alice both have Read on its unique scope. Remove Alice's individual grant and check the scenario score. Switch to Alice to inspect her remaining access path. Switch to Eve to observe a denied request. Restart with Approved exception to see the same grants evaluated against different policy evidence.

## Model

Projects has a Researchers grant. Study and Notes.txt inherit it. Protocol.txt has an independent copy and an extra Alice grant. Owner is a simulated administrator. Alice and Bob belong to Researchers. The sidebar indexes every readable resource. All personas and the scenario controls are available to the local operator. The identity selector is a simulation control, not authentication. Use only synthetic document contents.

For Python experiments import Site from simulator. Use reasons(user, item, action), change(actor, item, operation, principal, role), and score(). Construct a fresh Site for each run, or Site(exception=True) for the approved exception. Run the tests with `python3 -m unittest -v`.

This prototype models single-level group membership, Read/Edit roles, inheritance, and independent scopes. Sharing links, guests, Limited Access, Microsoft APIs and live-tenant validation are outside its current coverage.
