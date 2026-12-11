# Twinkly tree effects

Custom light effects for a 3D-mapped Twinkly Christmas tree, streamed live over your
home network. No app or cloud needed: Python 3 standard library only.

Built for a Twinkly TWD400STP tree (two controllers, 800 RGB lights), but it works with
any Twinkly lights that have a 3D map. All the controllers are treated as one 3D canvas.

## Setup

1. Map the tree in the Twinkly app with the camera scan (3D mapping).
2. Have your computer on the same network as the tree, then run:

```
python setup_layout.py
```

This finds the controllers and saves their maps to `layouts.json`. If none are
found, pass their IP addresses, for example `python setup_layout.py 10.0.0.5 10.0.0.6`.
`layouts.json` holds your own network addresses, so `.gitignore` keeps it out of git.

## Run

```
python tree.py list                    # show the effects
python tree.py goldensnow              # run until Ctrl+C
python tree.py blaze --seconds 60 --brightness 70
python tree.py show --seconds 30       # cycle through every effect
python tree.py restore                 # hand the tree back to its saved effect
```

When an effect stops, the tree goes back to the effect saved on it in the app.
If the Twinkly phone app is open while an effect runs, they fight for control; the
script takes it back every 3 seconds.

## Effects

| Effect | What it looks like |
|---|---|
| `aurora` | Northern lights: green, teal and violet curtains folding round the tree, with faint stars |
| `goldsnow` | White, gold and black snow raining down the tree in streams |
| `blaze` | The whole tree on fire, tongues of flame licking upward, sparks flying out the top |
| `tornado` | A swaying purple and green funnel with whirling bands and flung debris |
| `rings` | Thin multicolour rings spiralling down the tree |
| `goldflakes` | A dark tree with single gold lights drifting down like snowflakes |
| `multicolorsnow` | Twinkling multicolour flakes pile up on a white tree until it is all colour, then white snow piles back over it, and it cycles |
| `goldensnow` | The same piling snow in copper on white, with black flakes falling on the white parts |

### Multi color snow (`multicolorsnow`, `goldensnow`)

Flakes pile up from the bottom. Each buried bulb takes the colour of the flake that buried
it, starting pale and deepening to full colour (1.5 s) before the pile can climb any
higher. Once the tree is fully covered, the other colour falls and piles up the same way
in reverse (full, then pale, then white), and it cycles. Tuning lives in
`class MultiColorSnow` in `tree.py`: `DEPOSIT` (how fast it piles), `SATURATE`,
`PALE` and `KINDS` (flake counts and speeds). `goldensnow` sets its colour in `MULTI`.

## The front of the tree

`blaze` and `tornado` are drawn as the room sees the tree. `FRONT` in each effect is
the angle that faces the room (125 degrees on the original tree); change it to suit yours.

## Previews

`python preview.py <effect> out.png --frames 6` draws front-view snapshots of an
effect without touching the tree (needs Pillow: `pip install pillow`).

## LED colour notes

- LED green is very strong: keep it low in any mix.
- Any green in red reads orange, and noticeable green in orange reads yellow.
- Pure white looks pinkish on these bulbs; a warm white like (210, 190, 150) looks right.
- Dim colours look pale next to bright white, and LEDs can't show brown.

## Making your own effect

Add a class to `tree.py` with the `@effect` decorator and a `frame(self, px, t, dt)` method
that returns one `(r, g, b)` (0-255) per light. Each light has `x, y, z` (y is height,
0 at the bottom and 1 at the top), `angle` (around the trunk) and `radius` (distance
from the trunk). `t` is seconds since the start.

## Files

- `twinkly.py`: client for the Twinkly local API (discovery, login, modes, brightness, layout, live frames)
- `tree.py`: the effects and the runner
- `setup_layout.py`: builds your `layouts.json`
- `preview.py`: renders front-view previews
