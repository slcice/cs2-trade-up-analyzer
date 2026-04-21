# Loom Demo Script — 75 seconds

Goal: show CSFloat that this is a useful, polished feature they could bolt onto
their site. Lead with the result, not the plumbing.

## Before you hit record

- [ ] Open the deployed Render URL in a clean Chrome profile (no ad-blocker UI
      clutter).
- [ ] Make sure your Steam inventory is public.
- [ ] Pre-warm the Render instance: hit `/healthz` once so the first click
      isn't a 30s cold start.
- [ ] Close Slack / email notifications. Quit Docker. Put phone on silent.
- [ ] Zoom browser to 110% so text reads well at 720p.
- [ ] Have a single Chrome tab open on the landing page.

## Shot list

**0:00–0:08 — Hook (landing page)**
> "If you've ever stared at your CS2 inventory wondering which trade-ups are
> actually worth building — this does the math for you."

*[on screen: the landing page, cursor highlighting the three-bullet list]*

**0:08–0:15 — Sign in**
> "Sign in with Steam — OpenID only, no password — and it pulls your public
> inventory."

*[click **Sign in through Steam**, click through OpenID, land back on home]*

**0:15–0:25 — Analyze**
> "One click to analyze. Behind the scenes it's hitting CSFloat for the exact
> float of every skin and live market prices in parallel."

*[click **Analyze my inventory**, narrate over the spinner]*

**0:25–0:40 — Highest EV tab (the money shot)**
> "Results come back ranked three ways. Here's highest expected value — for
> each contract it shows input cost, expected output value, probability of
> profit, and every possible outcome with its float and price."

*[expand the top card, scroll through outcomes, hover a couple of thumbnails]*

**0:40–0:55 — Other two tabs**
> "Highest win rate flips the optimization — safest trade-ups first. And
> already-owned shows trade-ups I can complete right now without buying a
> single input."

*[click through **Highest Win Rate** → **Already-Owned Only**, expand top card
on each]*

**0:55–1:10 — Why CSFloat**
> "This runs entirely on the CSFloat API — floats from inspect links, prices
> from listings. I built it as a feature pitch. It could live inside
> csfloat.com as a logged-in user tool: we already know their inventory from
> their Steam-linked account, and CSFloat already has the price and float
> data."

**1:10–1:15 — CTA**
> "Source is on GitHub, demo link in the description — happy to chat about
> making it an official feature."

## Recording tips

- Record at 1080p, 30fps. Loom's default is fine.
- Camera bubble on, lower-right. Personal touch matters for a cold outreach.
- Cut the dead air between OpenID redirect and return — Loom's trim tool, or
  re-record that one segment.
- Keep total length under 90 seconds. CSFloat staff watching an unsolicited
  pitch will close a 3-minute video.

## Outreach message template

Paste the Loom link into a short email or Discord DM. Keep it to:

> Hi [name] — I built a CS2 trade-up analyzer on top of your API that ranks
> the best contracts hiding in a user's inventory. 75-second demo: [loom link]
> Live demo: [render link]. Source: [github link]. Happy to talk about making
> it a logged-in feature on csfloat.com — I think it's a natural fit since
> you already have the float and price data for every listing.

## Who to reach

- CSFloat team Discord: <https://csfloat.com/discord> — post in `#general` or
  DM a staff/mod.
- Email: check the site footer / contact page.
- Twitter/X: @csfloatcom.

Lead with the Discord — it's where the team actually hangs out.
