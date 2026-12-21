# World Engine desktop 5.7 • contract 2.22

Use the matching player, bridge and play skill together. Existing ordinary shifts, gifts and ship routes retain their behavior. New options appear when a save contains the relevant world data. These examples use disposable authored worlds. They do not establish that every generated world contains each feature.

## Player guide

- Choose a local employer's offer. Check the shift duration, pay and output or mentor. Accept the quoted terms to start. A changed quote requires a fresh selection. Withdrawal or changed terms during an unfinished contract can cause dismissal at settlement. Completed work can leave wages due. Collecting them does not repeat production.
- A piecework shift processes one batch. The employer supplies material and receives output. An apprenticeship counts qualifying shifts under a local mentor. A completed course grants the rule object. Interrupted work retains its remaining time.
- Accept an item loan through a local social offer. The NPC can refuse. Return the same quantity while carrying it near the lender. Late return lowers trust. One outstanding promise per character and lender prevents repeat borrowing. The consequence applies on return. There is no automatic collection.
- Read an authored source, then inspect the knowledge journal. A statement stays separate from the sender's belief. A deliberate lie reverses a held Boolean belief. Correct it with the same listener. Secret and rumor actions require their respective sources.
- Negotiate paid ship duties with willing companions and entrust them with gear and rations. Carry upkeep material. Check the sailing quote before approval. Each leg consumes upkeep and crew rations. Equipment stays with the crew. This models preventive maintenance. Hull damage is outside this milestone.

## Authoring and evidence

| Area | Configuration | Reproducible example |
|---|---|---|
| Jobs | Public funded NPC job metadata `player_work_contract` with mode `contract`, `piecework` or `apprenticeship`. Batch wage must equal pieces times rate. | tests/test_employment_222.py |
| Loans | Public NPC `social_offers` entry with `approach=request_help` and `promise={"due_hours": 2}`. Valid durations are integer hours from 1 through 720. | tests/test_social_debts_222.py |
| Speech | Use the discovery target column `claim_kind` for fact, secret or rumor. | tests/test_knowledge_222.py |
| Ships | Vessel item metadata `ship_operations` specifies crew_min, ration_item, equipment_item and maintenance_item. Paid party offer includes crew_ship_id. | tests/test_crew_222.py |

The automated groups are employment-222, debts-222, speech-222 and crew-222. The master checklist and evidence tables record reviewed outcomes. Isolated checks do not certify a live ChatGPT connection, full regression suite or installation on another PC.
