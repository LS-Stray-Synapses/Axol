---
status: active
tags: [architecture]
---
# Architecture overview

Axol is a model-agnostic agent architecture that mixes a working prototype runtime with the longer-term goal of adaptation, evaluation, and model creation. The repo already contains a live browser client, a prototype harness backend, and the core Python tool/model layer that the future runtime will build on.

It is inspired by the ideas in [DeepSeek Harness](../Research/DeepSeek%20harness.md) and the plugin-kernel pattern described in [ADR-0002](../Decisions/ADR-0002-plugin-kernel-runtime.md).

## Current implementation

```mermaid
flowchart TB
    subgraph Browser[Browser UI]
        UI[React app]
        Contract[Event contract]
    end

    subgraph Runtime[Current Python prototype]
        Mock[mock_server.py]
        Agent[Agent loop]
        Tools[Local + MCP tools]
        Models[ModelConfig + OpenAI-compatible adapter]
    end

    UI --> Contract
    Contract --> Mock
    Mock --> Agent
    Agent --> Tools
    Agent --> Models
    Tools --> Workspace[workspace/ + memory.md]
    Tools --> MCP[mcp_server.json]
```

This is the implementation that exists today:

- browser UI + socket contract
- FastAPI/WebSocket adapter for the prototype agent
- local workspace tool layer
- MCP tool discovery and execution
- simple model registry and OpenAI-compatible streaming across local backends

## Three-layer roadmap

| Layer | Role | Note |
|-------|------|------|
| **Runtime / current prototype** | Runs the agent loop and tool calls | implemented as mock server + Python agent runtime |
| **Harness Forge** | Builds and tunes harness compositions per model | planned |
| **Model Forge** *(later)* | Creates / fine-tunes models from recorded experiences | later |
| **Experience Store** | Curates runs into adaptation data and benchmarks | planned |

## Request lifecycle (prototype)

```mermaid
sequenceDiagram
    participant U as User / Browser
    participant H as mock_server.py
    participant A as Agent
    participant M as Model backend
    participant T as Tools

    U->>H: user_message
    H->>A: run agent turn
    A->>M: messages + tool schemas
    M-->>A: response / tool call
    A->>T: execute local or MCP tool
    T-->>A: result
    A-->>H: emitted event stream
    H-->>U: thinking / text / tool_call / tool_result / done
```

## Components

| Component | Note | Status |
|-----------|------|--------|
| Runtime / agent loop | `mock_server.py` + `modules/agent.py` | prototype |
| Model abstraction | `modules/models.py` + OpenAI-compatible config | active |
| Memory & context | `modules/local_tools.py` + `memory.md` | active |
| Tool system | `modules/local_tools.py` + `modules/mcp_tools.py` | active |
| Web UI & protocol | `web/` + `web/src/contract.ts` | active |
| Harness generation | [Harness Forge](Harness%20Forge.md) | planned |
| Self-adaptation | [Adaptation Loop](Adaptation%20Loop.md) | planned |
| Evaluation & benchmarks | [Evaluation](Evaluation.md) | planned |
| Experience recording | [Experience Store](Experience%20Store.md) | planned |
| Model creation / fine-tuning | [Model Forge](Model%20Forge.md) | later |
| Security direction | [Secure Axol](Secure%20Axol.md), [Threat Model](Threat%20Model.md) | active |
| Use cases (training, model swaps, coding, long jobs, others' work) | [Use Cases](Use%20Cases.md) | brainstorm |
| Containers (model + harness) | [Containers](Containers.md), [ADR-0005](../Decisions/ADR-0005-containers.md) | active |
| Accounts, roles, per-person data | [Accounts](Accounts.md), [ADR-0006](../Decisions/ADR-0006-accounts.md) | active |
| Job sandboxes and the launcher | [Sandboxes](Sandboxes.md), [what's next](Sandboxes%20-%20next.md), [ADR-0007](../Decisions/ADR-0007-job-sandboxes.md) | active |
| Experiment mode (planned) | [Experiment mode](Experiment%20mode.md) | planned |

Visual map: [Axol.canvas](Axol.canvas) (open in Obsidian).

## Remaining design work

The repo still contains the broader ambition to move from this prototype to a true adaptive kernel, but the implemented code already provides the foundations for that next step.

Back to [Home](../Home.md)
