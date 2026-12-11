"""Offline rules studio: an AI assistant drafts rule-pack, mapper and fixture change sets; humans publish.

Nothing here is on the claim path. The assistant works through the `rules-authoring` tool scope
(read packs, mappers and fixtures; fetch allowlisted sources; sandbox evaluate; run the gate; write a
draft). It has no claim tools and no publish tool. Publishing happens in the rules service, only after
the deterministic gate passes and two different people approve.
"""
