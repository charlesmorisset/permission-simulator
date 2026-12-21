# Permission simulator

## Purpose

Let participants explore SharePoint-style permissions through ordinary user and owner tasks in five independent fictional sites. Preserve the experimental conditions described in README.md. Keep research explanations, suggested fixes and answers to the experiments out of the participant interface.

## Development and verification

The application and its web interface live in simulator.py. Each example is an independent in-memory site. Keep the simulator self-contained and use the Python standard library.

Run the regression suite from the repository root with `python3 -m unittest -v`. Some tests bind an ephemeral loopback port. For interactive testing run `python3 simulator.py --no-browser --port 8000`. No setup script, tenant credentials or Microsoft services are required.

For changes to permission behaviour, check both an allowed and a denied action. For interface changes, exercise the affected workflow as the relevant personas. Report any checks that could not run.

## Acceptance criteria

The following requirements apply to the workflows affected by a change. The agent checks functional behaviour and documents evidence. The researcher reviews experimental choices and participant-facing changes.

| ID | Required property | How to check |
|---|---|---|
| F1 | Each site has distinct content, structure, permissions and history. | Change a link and a setting in one site. Switch away and back, then reset another site. Verify the first site's changes survive and its reset restores the original state. |
| F2 | Sharing authority depends on site policy and the acting user. | In City planning, share a brief as Alice. As Owner select Owners only. Confirm Alice can still edit but cannot share, and cannot change owner settings. |
| F3 | Direct grants, group membership, inheritance and links remain distinct sources of access. | Compare file and folder sharing. Remove a link while a separate grant remains, then check access after removing the final grant. Include a protected child scope. |
| F4 | Each owner can configure sharing within the simulated tenant ceiling. | Compare a permitted guest with a blocked recipient. Check that relaxing the site setting cannot override a stricter tenant setting. |
| S1 | Claims about fidelity distinguish documented behaviour from modelling assumptions. | For a changed rule, record its basis in README.md and add a regression case. Keep real-tenant conformance explicitly unverified unless independently tested. |
| P1 | Experiments operate offline on synthetic data. View as is a trusted persona selector. | Check that sharing, invitations and uploads require no real credentials, messages, remote calls or persistent participant records. |
| A1 | The interface presents ordinary SharePoint-style tasks without revealing the experimental condition. | Walk through sharing and managing access as a participant. Check labels, feedback and menus for research hints or disclosed solutions. |
| O1 | The researcher controls the hypothesis, scenario design and interpretation. | Flag changes to the intended permission anomaly or participant cues for researcher review. Keep proposed interpretations distinct from researcher conclusions. |

## Preferences

Prefer familiar SharePoint wording and interaction patterns where they accurately describe the simulation. When visual fidelity would imply a live service or misrepresent an action, describe the simulated effect accurately. Keep developer notes and experimental rationale in documentation.
