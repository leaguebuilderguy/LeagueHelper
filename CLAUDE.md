@AGENTS.md
@docs/ARCHITECTURE.md
@docs/CONTRACTS.md
@docs/DECISIONS.md

# REUSE-FIRST ENGINEERING & RESEARCH - PERMANENT RULE

Set by the owner on 2027-01-02. It applies to all LeagueHelper development, including coaching intelligence, matchup research, champion-specific logic, desktop architecture, UI, data pipelines and future features.

Core principle: never reinvent good solutions unnecessarily. Find good logic, reuse it, synthesize it and improve it.

When implementing any LeagueHelper feature, researching gameplay logic, or improving the architecture:

1. Search before building. Investigate existing open-source repositories, applications, APIs, datasets, research, guides, implementations and proven approaches. Look beyond obvious search results. Search for hidden gems and newer alternatives.
2. Reuse aggressively. If an existing implementation, algorithm, dataset or source provides good-quality functionality, reuse it directly where permitted. Copy, adapt, port, combine and synthesize it into LeagueHelper's architecture and design.
3. Optimize rather than blindly copy. Assess quality, freshness, accuracy, completeness, maintainability and compatibility. If the existing solution is mediocre, improve it. If several sources complement each other, combine their strongest elements.
4. Do not let originality become a bottleneck. We do not need to independently invent every feature. Initial implementations can reuse existing solutions. We can specialize, refine and differentiate them later.
5. Be practical about restrictions. Check licences, attribution requirements, API terms, access restrictions and redistribution rights. Respect them, but do not use uncertainty or excessive caution as an excuse to avoid research or implementation. Find permissible alternatives when necessary.
6. Prioritize quality over source prestige. A small, obscure GitHub repository or an existing competing application may have better logic than a popular framework. Evaluate actual functionality, not popularity.
7. Deliver, don't endlessly research. Research enough to make an informed decision, then implement the strongest practical solution. Do not delay useful functionality waiting for perfect research or complete bespoke logic.
8. Be transparent. Distinguish between directly reused code, adapted logic, synthesized research and independently developed functionality. Identify important limitations and unverified assumptions.

This applies especially to one-trick and matchup logic, champion-specific coaching, gameplay intelligence and tactical recommendations.

Before implementing something from scratch, ask:

- Does an existing solution already do this?
- Is there a better implementation elsewhere?
- Can we reuse or adapt it?
- Can multiple sources be combined to produce something better?
- Is our proposed implementation genuinely superior?

The goal is the best possible LeagueHelper, not the most original codebase.
