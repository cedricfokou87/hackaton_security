"""Appels au modèle. Une seule fonction : sortie JSON forcée via un outil. Les tests la remplacent par un faux LLM."""
from . import config

_client = None


def call_tool(system: str, user: str, tool: dict, max_tokens: int = 4000):
    """Retourne (sortie_structurée, usage{input_tokens, output_tokens})."""
    global _client
    if _client is None:
        from anthropic import Anthropic

        _client = Anthropic()
    resp = _client.messages.create(
        model=config.MODEL,
        max_tokens=max_tokens,
        system=system,
        tools=[tool],
        tool_choice={"type": "tool", "name": tool["name"]},
        messages=[{"role": "user", "content": user}],
    )
    usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens}
    for block in resp.content:
        if block.type == "tool_use":
            return block.input, usage
    raise RuntimeError("Le modèle n'a pas renvoyé de sortie structurée")
