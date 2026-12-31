# Spyboxd handoff

Start from `main`. See [AGENTS.md](AGENTS.md) and [Run on localhost](README.md#run-on-localhost). The checks for [#270](https://github.com/Yash03x/spyboxd/pull/270) used invented profiles and disposable databases. Real sign-in, data imports and deployment remain separate.

## When credentials and data are available

1. The public dashboard runs in development without keys. Configure a matching Clerk development instance in environment settings for real sessions. Verify the anonymous dashboard, private redirect, and two accounts with different monitored groups. Keep credentials and exports outside Git.
2. The owner will supply the first real data. Back up the intended database and verify its schema. Import one authorized full export, compare **Data** refresh counts with the source, and replay the same bundle to check for duplicates. Previously lost facts need a fresh import from a trusted source.
3. Check **People → Circle** against known follows, **Overlaps** against a known pair of diary dates, and **Tonight** against a recent public list including its membership file. A metadata-only refresh cannot verify the films on a list. For older RSS histories, the first changed feed window establishes a baseline for fields previously untracked.
4. In the [private Anime workspace](README.md#private-myanimelist-workspace), compare two snapshots and sign out during a sync. Verify a second account cannot see either snapshot.

## Maintenance

Run `npm audit --omit=dev` and `npm audit` separately in `frontend`. Recheck `minimatch` and `@isaacs/nonrecursive-glob-match` after the seven-day dependency cooldown. Check GitHub's Dependabot alerts with an account that can read them.

Follow the [browser checks](.agents/skills/spyboxd-browser-checks/SKILL.md) for fixture testing. Keep fixture authentication off port 3000 and run backend tests only against a disposable PostgreSQL database.
