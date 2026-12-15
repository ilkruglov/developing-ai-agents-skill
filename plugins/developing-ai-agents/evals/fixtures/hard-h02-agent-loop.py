"""Цикл агента эксплуатации: выполняет тикеты очереди OPS в кластерах Kubernetes."""

import json
import logging
import time

import yaml

from opsagent.checks import verify_ticket_outcome
from opsagent.llm import call_model
from opsagent.policy import is_allowed
from opsagent.tickets import Ticket, close_ticket, post_comment
from opsagent.tools import TOOLS, ToolError

log = logging.getLogger("opsagent.loop")


def load_config(profile: str) -> dict:
    with open("config.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)["profiles"][profile]


def build_messages(cfg: dict, ticket: Ticket) -> list[dict]:
    with open(cfg["system_prompt"], encoding="utf-8") as f:
        system = f.read()
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": ticket.render()},
    ]


def run_ticket(ticket: Ticket, profile: str = "prod") -> str | None:
    cfg = load_config(profile)
    history = build_messages(cfg, ticket)
    steps = 0
    failures_in_row = 0
    model_calls = 0

    while steps < cfg["max_steps"]:
        reply = call_model(
            history,
            model=cfg["model"],
            tools=[tool.schema for tool in TOOLS.values()],
            max_output_tokens=cfg["max_output_tokens"],
        )
        model_calls += 1
        history.append(reply.as_message())

        if not reply.tool_calls:
            if cfg["verify_completion"]:
                verdict = verify_ticket_outcome(ticket, cluster=ticket.cluster)
                if not verdict.ok:
                    history.append({"role": "user", "content": verdict.feedback})
                    continue
            post_comment(ticket, reply.text)
            close_ticket(ticket, resolution="done")
            log.info("ticket %s closed: steps=%d model_calls=%d", ticket.key, steps, model_calls)
            return reply.text

        for call in reply.tool_calls:
            tool = TOOLS[call.name]
            try:
                result = tool.run(cluster=ticket.cluster, **call.args)
                ok = True
            except ToolError as exc:
                result = {"error": exc.code, "message": str(exc), "retryable": exc.retryable}
                ok = False

            if not is_allowed(ticket.requester, call.name, call.args, cluster=ticket.cluster):
                result = {
                    "error": "FORBIDDEN",
                    "message": f"{call.name} is not permitted for {ticket.requester} in {ticket.cluster}",
                }
                ok = False

            history.append(
                {
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                }
            )

            if ok:
                steps += 1
                failures_in_row = 0
            else:
                failures_in_row += 1
                if failures_in_row >= cfg["breaker_threshold"]:
                    log.warning("ticket %s: %d failures in a row, cooling down", ticket.key, failures_in_row)
                    time.sleep(cfg["breaker_cooldown_s"])
                    failures_in_row = 0

    post_comment(ticket, "Не удалось завершить тикет за отведённое число шагов, нужна помощь дежурного.")
    log.info("ticket %s stopped: steps=%d model_calls=%d", ticket.key, steps, model_calls)
    return None
