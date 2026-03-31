# Pipeline Example: Research → Write → Review

This example shows a two-agent pipeline: Asuka collects research, then Rei writes a document based on it.

## Scenario

> "Summarize the key differences between vector databases and traditional databases, and write a document about it."

The orchestrator (tyg) breaks this into:

1. **task_research_001** → Asuka: collect and structure the research
2. **task_write_001** → Rei: write the document from Asuka's output

Since task 2 depends on task 1, they're serialized. `next_step` of task 1 is `rei`, so Gojo will automatically route to Rei on approval.

---

## Step 1: Dispatch to Asuka

```bash
bash dispatch_task.sh \
  asuka \
  "task_research_001" \
  "Research: vector DB vs traditional DB" \
  "Research key differences between vector databases and relational/document databases" \
  "rei" \
  "【Task】task_id: task_research_001.

Research and summarize:
1. What is a vector database? Key characteristics.
2. How does it differ from relational databases (MySQL, PostgreSQL)?
3. How does it differ from document databases (MongoDB)?
4. Typical use cases for each.
5. Popular vector DB options (Pinecone, Weaviate, Qdrant, etc.)

Output format: structured markdown, ~500-800 words.
Save to: ./results/task_research_001.md

Steps:
1) python3 agent_workflow.py start asuka task_research_001 'vector DB research'
2) Research and write structured notes
3) python3 agent_workflow.py done asuka task_research_001 '<summary>' 'rei' 'Vector DB research' 'research differences'"
```

---

## What Happens Next (Automatic)

```
Asuka starts → sets status=running, agent=busy
Asuka researches → writes ./results/task_research_001.md
Asuka calls done → status=review, sessions_send to Gojo

Gojo reviews:
  ✓ Requirement fit: all 5 points covered
  ✓ Accuracy: checked key claims
  ✓ Quality: clear structure, appropriate length
  → calls gojo_workflow.py pass ... next_step=rei

Gojo's pass script:
  → status=done for task_research_001
  → outputs [LLM_SESSIONS_SEND] sessionKey=agent:rei:main
  
Gojo calls sessions_send to Rei with:
  【Task Handoff】 task_research_001 approved.
  Original requirement: write document based on this research
  Research output: <summary>
  
  Please execute: task_write_001 ...
```

---

## Step 2: Rei Writes the Document

Rei receives the handoff and executes task_write_001:

```bash
# (This would be in Rei's task instruction, sent by Gojo after research is approved)

python3 agent_workflow.py start rei task_write_001 "write vector DB document"

# Rei reads task_research_001.md and writes the document
# Creates the document in the knowledge base

python3 agent_workflow.py done rei task_write_001 \
  "Document created: https://your-kb.example.com/doc/12345" \
  "tyg" \
  "Vector DB vs Traditional DB document" \
  "Write document based on Asuka's research"
```

---

## Step 3: Gojo Reviews Rei's Work

```
Gojo reviews:
  ✓ Document link is accessible
  ✓ Content covers all research points
  ✓ Writing quality check (humanizer pass)
  → calls gojo_workflow.py pass ... next_step=tyg

Gojo's pass script:
  → status=done for task_write_001
  → sends notification to user (tyg/fy):

[Gojo✅] Vector DB vs Traditional DB document — Passed

📊 Summary:

• Document created at: https://your-kb.example.com/doc/12345

• Covers: vector DB characteristics, comparison with relational/document DBs, use cases, popular options

• ~650 words, clear structure, no AI-isms detected
```

---

## Key Takeaways

1. **next_step drives routing**: Setting `next_step=rei` on the research task means Gojo automatically routes to Rei on approval — the orchestrator doesn't need to watch and manually dispatch.

2. **Gojo is the only notification path**: Agents don't message the user directly. All results flow through Gojo → orchestrator. This means every result has been quality-checked.

3. **Failures are handled gracefully**: If Gojo rejects Asuka's research, Asuka gets a specific rework request with what to fix. The orchestrator is only notified if it escalates to `qafailed` (3 rejections).

4. **The orchestrator can do other things**: Once tyg dispatches task 1, they're free. The pipeline runs autonomously until Gojo sends the final result.
