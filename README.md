# XAC Permission Lab

Run `python3 simulator.py` to open the local web interface. Python 3 and its standard library are sufficient. The program keeps synthetic content and permissions in memory. Ctrl-C stops the server.

## Independent experiments

Use the site picker at the top to visit each workspace. Switching retains each site's edits, links and history until the process exits. **Reset this site** restores only the current example.

| Site | Experiment |
| --- | --- |
| Research workspace | Redundant individual grant on Projects / Study / Protocol.txt |
| Museum collections | Approved exception on Catalogue / Loans / Overseas / Loan agreement.txt |
| Journal editorial board | Missing group grant on Submissions / Issue 12 / Review queue / Manuscript.txt |
| City planning | Excess editing rights on the Consultations library |
| Coastal observatory | Stale permission scope on Field records / Buoys |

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
