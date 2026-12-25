# XAC Permission Lab

Run `python3 simulator.py` to open the local web interface. Python 3 and its standard library are sufficient. The program keeps synthetic content and permissions in memory. Ctrl-C stops the server.

## Generate sites from JSON

Each [scenario](scenarios/) is an independent JSON file. Copy the [working template](templates/scenario.json) into that directory, choose a unique `name` and `title`, then edit the snapshot and history together. Associate [scenario.schema.json](templates/scenario.schema.json) with `scenarios/*.json` in a JSON editor for field and type checks. The simulator also checks cross-references and history consistency using only the Python standard library.

```sh
# Check all scenarios, or check one without starting a server
python3 simulator.py --validate
python3 simulator.py --validate --scenarios templates/scenario.json

# Run one site, or open the full collection
python3 simulator.py --scenarios scenarios/06-procurement.json
python3 simulator.py --scenarios scenarios
```

Directories load all immediate `*.json` files in filename order. The first site opens by default. File names do not determine site identity. Reset restores the loaded snapshot. Restart to load edits. Existing version 1 multi-site catalog files with a `scenarios` object and optional `defaults` remain supported. For older tasks pointing at the former bundled `scenarios/sites.json`, change the path to `scenarios` or a specific file.

Standalone files require `version` (1), `name`, `title`, `library`, `paths`, `policy`, `expected` and `history`. Title-derived URL identifiers must be unique. Use ASCII letters, numbers, spaces and hyphens, starting with a letter or number. Paths map files to synthetic text. They start in the primary library unless prefixed with `/`, as in `/Archive/2025/Notes.txt`. Each resource name identifies one item across the site. Folders are inferred from the paths.

| Field | Meaning |
|---|---|
| `policy` | Researcher description, kept out of participant pages. |
| `expected` | Intended permission scopes, including the site root. Each maps principals to roles. Omitted descendants inherit. An empty object explicitly breaks inheritance. |
| `overrides` | Initial differences from the intended state. Each entry replaces the entire assignment map for that resource. |
| `settings`, `memberships` | Maps of setting names to string values and group names to arrays of personas. See the catalog and `SETTINGS` in simulator.py for supported settings. |
| `protected` | Array of resource names excluded from folder propagation. |
| `pending` | Array of objects with `user` and `item`. The scoring check requires approval. |
| `links` | Array of owner-created links with `item`, `audience`, `role` and, for Specific people, `recipient`. Reset generates new tokens and lifetimes. |

### Past actions

Each `history` is a chronological array of synthetic actions before the experiment. Every entry has a UTC timestamp `at` (e.g. `2025-01-01T09:00:00Z`), an `actor` and an `action`. The histories illustrate possible prior activity. They are fictional, and the simulator does not infer real user intent from them.

| Action | Other fields and consistency rules |
|---|---|
| `create_user` | `user` names an existing simulated persona. Owner is present initially. Record other users before they act, receive grants or join a configured group. This does not create login credentials. |
| `create_file`, `delete_file` | `path` follows the same convention as `paths`. Create before deleting. Surviving paths must match the snapshot. |
| `set_permissions` | `item` and `grants` replace all direct grants at that scope. The last recorded assignments must match `expected` with `overrides` applied. Record every distinct scope, including the site root. |
| `create_link` | Use the same fields and order as `links`. Never include a bearer token. |
| `request_access` | `actor` is the requester. Pair it with `item` to match a pending request. |

The opening snapshot supplies file contents, groups, settings and permissions. History is checked for consistency, without replaying actions or evaluating historical authorisation. Python exposes historical records as `site.history` and subsequent live changes as `site.events`. Participant pages omit the history and scoring criteria.

Scenario files contain the experiment conditions. Give participants the running site alone when those conditions must stay hidden.

## Run an agent from JSON

```sh
python3 agent.py agents/procurement.json
python3 agent.py agents/approval.json
```

The runner executes a deterministic sequence of browser-style HTTP operations in a fresh, isolated site. It signs in as one fixed persona, follows links and uses session cookies and form tokens. It needs only Python's standard library. There is no language model or external service. A run ends when the steps finish or an action fails. Its in-memory changes disappear on exit. Use the interactive server for a shared, long-running experiment.

A task file contains exactly these fields. Set `catalog` to a scenario file or directory relative to the task file. Set `scenario` to the exact scenario name. Choose `user` from Owner, Alice, Bob, Eve, Partner, Supplier or Guest. For example, save this file under `agents/`.

```json
{
  "version": 1,
  "catalog": "../scenarios/01-redundant-grant.json",
  "scenario": "Redundant grant",
  "user": "Alice",
  "steps": [
    {"action": "open", "name": "Study"},
    {"action": "open", "name": "Protocol.txt"},
    {"action": "read"}
  ]
}
```

Each step acts on the page returned by the previous step, beginning at the primary library. Use exactly the input fields listed below with string values.

| Action | Additional fields |
|---|---|
| `list`, `read` | None. Return current row names or the open document's text. |
| `open` | `name` of one unambiguous page link, including breadcrumbs and Site permissions |
| `search` | `query` within the current library |
| `edit`, `review` | `content` for the replacement text or comment |
| `folder`, `rename` | `principal` for the new folder or file name |
| `upload` | `principal` for the new file name and `content` |
| `grant` | `principal` and `role` |
| `revoke` | `principal` |
| `break`, `restore`, `protect`, `unprotect`, `request` | None |
| `approve`, `decline` | `principal` and `target` on Site permissions. Approval also requires `role`. |

Standard output is a JSON object containing the scenario, user and ordered results. Navigation and successful form submissions return `null`. Requests are logged to standard error. Invalid input or an unavailable action exits with a nonzero status. The [procurement task](agents/procurement.json) demonstrates reading back an edit. The [approval task](agents/approval.json) handles a pending request.

## Test suites

Run from the repository root. The first command runs both standard-library suites. HTTP tests use ephemeral loopback ports. The optional browser suite needs Playwright for Python and either system Chromium or Playwright's Chromium.

```sh
python3 -m unittest -v
python3 -m unittest discover -s tests/regression -v
python3 -m unittest discover -s tests/functional -v
python3 -m unittest tests.browser.workflows -v
```

## Sessions and browser agents

Run `python3 simulator.py --no-browser --port 8000 --as-user Alice` to give a browser agent one simulated account. Open the printed address in a fresh browser context and press **Sign in**. Keep the same context for the task. Cookies carry the identity across tabs, links and site changes. No password, Microsoft account, API key or external service is involved.

- Omit `--as-user` for trusted experiments. Select a persona at sign-in and use **View as → Switch** to change it across all tabs in that context. The picker is trusted. Use the fixed option for agents that must stay in role. It restricts the entire server, including new browser contexts. Anyone with access to the host process can still change the simulator.
- For two participants on one server, use separate cookie jars in trusted mode. They see each other's permitted changes. Run separate processes on different ports for independent experiments. Sign-out ends a session. Reset restores one site for everyone. Restart clears everything.
- Session IDs are opaque, server-side and held in HTTP-only, SameSite=Lax browser cookies. Idle sessions expire after 30 minutes by default. Set `--idle-seconds` to change this. Sign-in and switching rotate the session and form token. Refresh stale forms after switching. Shared URLs carry link permissions, never the sender's identity. Treat them as private.
- An HTTP client can follow the same HTML workflow. Keep cookies, GET the destination, submit the sign-in form to `/session` with its hidden fields and clicked button, follow redirects, then use freshly rendered forms. No credentials belong in a URL. The server binds to loopback and uses plain HTTP for synthetic data only.

### Agent walkthrough

As Alice, open **Regional procurement**. In **Tenders**, follow **Capital works → 2026 round → Bridges → Lot 4 → Technical → Panel → Scoring**. Open **Matrix.txt**, add a short note and save. Close the preview, return to **Panel** via the breadcrumb, then search the library for `Matrix` and confirm the saved text. Try sharing it and compare what is available to an owner. As a separate owner task, handle the pending panel request in **Site permissions**, check Commercial and compare **Published notices** before and after.

The left navigation lists accessible libraries. Select a name to open it, choose a row checkbox for its commands or use **⋯** for item actions. Search matches names within the current library and respects access. **New folder** and **Upload** operate in the current folder. A deep link such as `/sites/regional-procurement/Tenders/Forms/AllItems.aspx` opens a library. Folder and document links encode a server-relative path in `id`.

This is a local approximation of modern SharePoint library navigation. Paths, single-row selection, text previews, search, cookies and command menus are simulator implementations. Names must be unique across a site. There is no Microsoft identity federation, Office editor, Graph API, multi-select or SharePoint search index. Exact interface and tenant parity are unverified.

## Independent experiments

Use the site picker at the top to visit each workspace. Switching retains each site's edits, links and history until the process exits. **Reset this site** restores only the current example.

| Site | Experiment |
| --- | --- |
| Research workspace | Redundant individual grant on Projects / Study / Protocol.txt |
| Museum collections | Approved exception on Catalogue / Loans / Overseas / Loan agreement.txt |
| Journal editorial board | Missing group grant on Submissions / Issue 12 / Review queue / Manuscript.txt |
| City planning | Excess editing rights on the Consultations library |
| Coastal observatory | Stale permission scope on Field records / Buoys |

### Additional scenarios

The following 15 sites extend the five original experiments. These are proposed researcher tasks. Keep task instructions and scoring outside the participant interface.

| Site | Owner task |
|---|---|
| Regional procurement | Resolve Bob's pending Panel request with Review, remove Eve from Commercial and preserve public notices. |
| Clinical trials | Approve Partner for Review on Monitoring and verify the protected Source branch stays private. |
| Merger integration | Restore channel-independent Microsoft 365 group inheritance on Systems, isolate People to Bob and check Legal hold. |
| Rail infrastructure | Restore Revision C under Design, preserve the archived revision and give Partner Read on Handover. |
| Finance close | Restrict Payroll to Alice with Edit, give Bob Review on Adjustments and check the site allowlist. |
| Supplier exchange | Reduce Partner to Review on Terms while retaining internal Pricing and the existing-guest policy. |
| Broadcast desk | Restore private channel inheritance on Scripts without opening Rights or changing Press kit. |
| Port logistics | Restrict Customs to Bob with Edit while the shared channel can still contribute to schedules. |
| Scholarship office | Remove Eve from Identity and replace her Read on Essay with Review. Check download separately. |
| Records office | Restore Box 17 inheritance and keep the embargo owner-only with access requests disabled. |
| Public outreach | Block Eve's download on Release and remove the separate Anyone link while retaining Alice's Edit. |
| Assurance team | Grant Partner Read on Testing without propagating into protected Exceptions. Check the Reports library. |
| Community grants | Make Supplier upload-only on Drop box and verify researchers can still process submissions. |
| Emergency operations | Restore Researchers as contributors on Dispatch, reserve Medical for Bob with Edit, remove the organisation link on Triage and restore Update inheritance in Situation reports. |
| Habitat restoration | Work across three libraries. Restrict Nesting to Alice with Read, revoke Partner's Coordinates link, restore Counts inheritance, keep Publications visible and give Partner Contribute and Bob Edit on Exchange. |

For long runs, verify each permission change as the affected person, revisit a sibling scope, then return to the original site. Score before adding or moving resources. `Site.score()` compares the original hierarchy, intended grants, additional links and per-person document actions against the scenario baseline. Seeded requests and protected scopes have additional checks. Scores do not validate every setting or the contents of edited files.

## Sharing

Open **Site permissions** in the site header as Owner. Each example has independent settings, membership and guest invitations. Reset restores its initial configuration. The tenant ceiling is an experimental input per site so changing one experiment cannot affect another. On Microsoft 365 an organisation administrator controls that ceiling.

Use **View as → Alice** in City planning. Alice inherits Edit on the briefs through Researchers and can share them. Switch back to Owner, choose **Site permissions → Who can share → Owners only**, and save. Alice can still edit the briefs. Sharing now reports the restriction.

| Control | Effect in the simulator |
|---|---|
| Site sharing and membership | Three sharing modes distinguish granting site access from sharing individual content. Owners, Members, Visitors and Researchers are site-local. Group-connected and channel profiles add membership from the selected simulated source. |
| External sharing | The stricter tenant/site ceiling applies. Partner starts as an existing authenticated guest, Supplier as a new external recipient, Guest as an anonymous link holder. Domain and external-sharer group restrictions, guest external resharing and restricted site access are configurable. |
| Links | Additional links have independent tokens. Updating a primary link retains the token. Anyone links support expiry and view-only issuance. Existing-access links supply navigation. A view-only or blocked-download link cannot remove a separate grant. |
| Guest access | Guest invitations carry a timestamp. Configure a lifetime, suspend access by policy, or renew a guest from settings. Removing a policy block can reactivate existing assignments. |
| Direct sharing and folders | Grant access copies inherited assignments when a unique scope is needed. Choose whether folder shares reach accessible uniquely secured descendants. Manage access can protect individual scopes from propagation. |
| Library actions | Read, Edit, Contribute, Review, Block download, Upload and direct Full Control are fixed simulated permission bundles. Document actions include download, comment, edit, rename, copy, move and delete. Upload creates synthetic text. List management is represented by creating a library. Ancestor navigation exposes the route to readable children and filters siblings. |
| Requests | Named users can request an inaccessible item. Owners can approve with a permission level or decline in Site permissions. |

### Fidelity

The simulator applies the same delegation checks to each readable, separately secured descendant as it would to sharing that item directly. This modelling choice prevents folder sharing from extending a user's authority. For example, sharing a folder with Edit skips a separately secured file where the sharer has only Read. Protected scopes remain excluded.

This is an offline behavioural model. View as selects a trusted test persona. Directory membership, invitation redemption, review and download restrictions, Teams membership sources and folder propagation are simulator rules. In particular, block download controls the download operation, and folder link propagation takes a snapshot of eligible unique scopes. There is no Microsoft login, email delivery or live Graph/Teams integration. Real-tenant conformance is unverified.

Microsoft reference material: [member sharing and access requests](https://support.microsoft.com/en-us/sharepoint/sharepoint-sharing-and-permissions/set-up-and-manage-access-requests), [permission levels](https://learn.microsoft.com/en-us/sharepoint/understanding-permission-levels), [external sharing settings](https://learn.microsoft.com/en-us/sharepoint/turn-external-sharing-on-or-off), [sharing links](https://learn.microsoft.com/en-us/sharepoint/shareable-links-anyone-specific-people-organization).

## Python experiments

Import Site from simulator, e.g. `Site(scenario="Stale folder permissions")`. Use reasons(user, item, action, token), change(actor, item, operation), share_link(actor, item, audience, role, recipient), and score(). The Python attributes site.policy and site.events provide the scenario policy and change history for experiments. Run `python3 -m unittest -v` for regression tests.
