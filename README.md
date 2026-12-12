# Configo

Configo is a web tool that configures a GNS3 network lab without typing commands on each device. You upload your GNS3 topology, fill in a few pages (identity, IP addresses, routing, switching), and click **VALIDATE**. The backend checks the values, then applies them to the real devices in GNS3.

On top of this deterministic tool sits an **AI agent**: instead of filling in forms, you type a goal such as *"Put PC1 and PC2 in separate VLANs"* or *"Make all devices reach each other"*. The agent reads the real network state, proposes a plan, applies it after your approval, and proves the result with connectivity tests.

## The problem

Configuring routers and switches by hand is repetitive and error-prone. One wrong mask or a duplicate IP breaks connectivity, and finding the cause means logging into every device. Configo checks your input first, reads the devices' real state, and verifies the result.

## Features

- Upload a `.gns3` file; the topology is drawn on every page.
- **Device Identity**: hostnames and passwords.
- **IP Addresses**: addresses and gateways, pre-filled with what is really configured on the devices.
- **Routing**: OSPF, RIP, and static routes.
- **Switching**: VLANs and access/trunk ports (Open vSwitch).
- **Deploy and verify**: pushes the config, then checks OSPF neighbors and PC-to-PC pings.
- **AI agent**: goal in plain language, plan, human approval, proof.

## Screenshots

### The website

**Upload page.** Import a `.gns3` file to start.

![Upload page](docs/01-landing.png)

**Device Identity.** The topology is drawn from the uploaded file, and the table is filled with the hostnames really configured on the devices.

![Device Identity page](docs/02-device-identity.png)

**IP Addresses.** Addresses and gateways read from the real devices, with the IPs shown on the topology drawing.

![IP Addresses page](docs/03-ip-addresses.png)

**Routing (static routes).** OSPF, RIP, and static routes each have their own table.

![Static routing page](docs/04-routing-static.png)

### The AI agent

**Menu.** The agent is a page of the same site, next to the configuration pages.

![Menu with the AI Agent entry](docs/05-menu-ai-agent.png)

**Agent page.** Type a goal in plain language.

![AI Agent page](docs/06-agent-page.png)

**Read-only goal.** The agent reads the topology and the real state, pings, and reports. Nothing is changed.

![Agent read-only report](docs/07-agent-readonly-report.png)

**Plan waiting for approval.** The agent proposes one validated plan, and nothing is applied until a human clicks **Approve**.

![Agent plan waiting for approval](docs/08-agent-plan-approval.png)

**Applied and verified.** After approval the plan is applied through the same functions the website uses, then the agent pings to prove the result.

![Agent applied the plan and verified with a ping](docs/09-agent-applied-ping.png)

## How it works

```
Browser (Configo pages + AI Agent page)
   |  upload .gns3, VALIDATE, or type a goal
   v
FastAPI backend (server.py)
   |- confico_core.py   validators + config generation (plain code, no AI)
   |- apply_config.py   reads real values from the devices, applies changes
   |- console.py        runs read-only commands (show, ping) on a device
   |- deploy.py         pushes the config, then tests the result
   |- gns3_client.py    reads the topology from the GNS3 REST API
   |- agent.py          the agent loop, tools, and system prompt
   |- real_lab.py       connects the agent to the real GNS3 lab
   '- agent_api.py      endpoints: start a run, status, approve/reject
   v
GNS3 lab: FRRouting routers, Open vSwitch switch, VPCS PCs
```

## Design decisions

1. **The AI never decides what is valid.** Duplicate IPs, overlapping subnets, a gateway outside its subnet, and networks that are not directly connected are checked by deterministic code.
2. **Read before write.** Each page reads the real values from the devices first, and unchanged values are not sent again.
3. **Everything is verified on the devices.** A test result (OSPF `Full`, successful pings) decides success.
4. **Nothing runs without a human click.** Console commands pass a character whitelist.

## The AI agent

The agent is an LLM (Google Gemini) with tools and a loop:

```
Goal -> LLM picks a tool -> your code runs it -> real device output -> LLM decides the next step -> repeat until verified
```

**Tools:** `get_topology`, `get_state`, `run_show` (read-only), `ping`, `verify`, and `propose_plan`.

**Safety layers:**

- `run_show` accepts only `show` commands.
- `propose_plan` runs the same validators as the website, on a copy of the state, before anything is shown to the user.
- Every change needs a click on **Approve**. Rejecting leaves the devices untouched. Approval times out after 5 minutes (counts as reject).
- Step limit, and only one agent run at a time.
- Passwords are masked before text is sent to the LLM.
- Device output is treated as data, never as instructions.

The agent works only on devices that already exist in the project. It never adds routers or switches. It currently covers identity (hostname, password), IP addresses, VLANs and ports, and OSPF.

## Requirements

- Python 3.13
- GNS3 (server running locally) with a project containing FRRouting, Open vSwitch, and VPCS nodes
- A free Google Gemini API key (https://aistudio.google.com)

## Setup

```bash
python -m venv venv
venv\Scripts\activate
python -m pip install fastapi uvicorn requests python-dotenv
```

Create a file named `.env` (it is ignored by Git) next to `server.py`:

```
GEMINI_API_KEY=your_key_here
GNS3_PROJECT=test1
```

`gns3_client.py` reads the GNS3 login from your local `gns3_server.ini`, so no GNS3 password is stored in the code. You can also set `GNS3_USER` and `GNS3_PASSWORD` as environment variables.

## Run

1. Open GNS3, open your project, and **start all nodes**.
2. Start the server (without `--reload`, because the agent keeps its runs in memory):

```bash
python -m uvicorn server:app
```

3. Open http://127.0.0.1:8000/ and import your `.gns3` file.
4. Use the pages and click **VALIDATE**, or open the **AI Agent** page at http://127.0.0.1:8000/agent.

Example goals for the agent:

```
Check the current state of the lab and tell me what is configured. Do not change anything.
Configure OSPF area 0 on both routers for the network 192.168.10.0/24 and verify that the neighbors come up.
Put PC1 and PC2 in separate VLANs
Make all devices reach each other
```

You can also run the agent from the terminal:

```bash
python agent.py "Check whether PC1 and PC2 can reach each other. Do not change anything."
```

## Project status

**Built:** upload page, Device Identity, IP Addresses, Routing (OSPF, RIP, static), VLANs, validators, reading and applying on real devices, deploy with verification, and the agent loop with its web page. The Switching page is the newest and still being tested.

**Not built yet:** Trunking, STP, and Port Security pages; RIP and static routes as agent tools; a systematic evaluation of the agent on fault scenarios.

## Limitations

- The agent works on the live GNS3 project, not on the uploaded file. The upload only draws the topology.
- VPCS forgets its IP when a node restarts, so IPs must be applied again after a restart.
- Open vSwitch has no VLAN objects: a VLAN exists only as a tag on a port.
- Do not use VALIDATE and the agent at the same time (both open device consoles).
- Goal text, hostnames, IPs, and device output are sent to Google when the agent runs. Use lab values only and never real passwords.
- LLM behavior varies between runs. The validators and the approval step keep the outcome safe.

## Project layout

| File | Role |
|---|---|
| `server.py` | FastAPI app and API routes |
| `confico_core.py` | Validators and config generation |
| `apply_config.py` | Read real values and apply changes |
| `apply_routing.py`, `merge_routing.py`, `patch.py` | Helper scripts from development |
| `console.py` | Read-only console commands |
| `deploy.py` | Push full config and verify |
| `gns3_client.py` | GNS3 REST API client |
| `agent.py`, `real_lab.py`, `agent_api.py` | The AI agent |
| `configo.html`, `routing.js`, `switching.js`, `topology.js` | Frontend |
| `agent.html`, `agent_page.js` | Agent frontend |
| `nl_parser.py`, `nl_planner.py` | Early natural-language experiment (not used by the agent) |

## Reference

Lin, Zhou, Yu. *An LLM-based Agentic Framework for Accessible Network Control.* ACM SIGMETRICS Performance Evaluation Review, 53(2), 2025. The agent follows the same architecture: an LLM agent, a live network-state memory, a verifier, and human feedback.
