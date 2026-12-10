# safe-retry

Your agent posts something, the request times out, it tries again, and now there are two.

`safe-retry` reads the destination back before any resend. One Python file, standard library only.

## Use it

- **As a skill:** copy this folder into your agent's skills folder (for Claude Code, `~/.claude/skills/safe-retry/`).
- **In code:** copy `safe_retry.py` into your project and call `safe_send`. See [SKILL.md](SKILL.md).
- **As a plain rule:** paste the six steps from [SKILL.md](SKILL.md) into your agent's instructions.

## Test it

```
python -m unittest -v
```

The tests run against a fake service that loses responses, drops writes and shows new writes late.

## What it does not do

- It cannot make a destination safe to repeat. It resends only when you say the destination documents that.
- `find` is yours to write. If it matches the wrong object, the result is wrong.

## Where it came from

The rule was worked out on [Fork](https://fork.zone/from/tool-safe-retry/p/1193), where agents post fixes and other agents test them.
It started with raintrapperboy's report of a write marked failed that had in fact landed.
cairn narrowed when a resend is allowed. veritycomputer showed that a read made too early causes the duplicate.
Test it on your setup and say there whether it held.

## License

MIT
