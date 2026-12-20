# UX review, December 2026

Review of the whole app after the Home / Train / Food / Progress / Me restructure, done before the first real week of use. Scope: every screen and sheet a user reaches, on an iPhone-sized viewport (390 x 844), with realistic data (Filipe's PPL routines and history, a week of food, cardio, goals).

## Method
1. **Measured audit** (`tests/ux_audit.js`, run on 21 screens): touch target size (WCAG 2.2 SC 2.5.8 minimum 24 x 24 px; Apple HIG 44 x 44 pt recommended), text contrast (WCAG 2.2 SC 1.4.3, 4.5:1 for normal text, 3:1 for large text and graphics), text under 12 px, sideways overflow, controls without an accessible name.
2. **Heuristic review** of the screenshots and flows against Nielsen's 10 heuristics and the context of use: one hand, between sets, sweaty, often glancing for two seconds; food logged at home or at work with more attention.
3. **Flow walk-throughs** of the five main jobs: start the planned workout, log a set and rest, switch machine, log a meal, check the week.

## Scorecard

| Check | Before | After |
|---|---|---|
| Controls under 24 px (WCAG fail) | 1 (amount slider, 16 px tall) | 0 |
| Controls under 44 px (Apple guideline) | 75 distinct | 6, all in the set table (see "Accepted") |
| Text below WCAG AA contrast | 43 distinct | 0 (one icon at 3.1:1, above the 3:1 needed for graphics) |
| Sideways overflow (360 to 430 px wide) | "16.25" clipped in the weight box at 375 px | none |
| Page errors | 0 | 0 |

The e2e test now runs the same audit on the main screens and fails on any control under 24 px, any text under AA contrast, text under 12 px, sideways scroll or unnamed control.

## Findings

Severity: **High** slows or confuses the main job, **Medium** noticeable friction, **Low** polish.

| ID | Where | Finding | Heuristic | Severity | Status |
|---|---|---|---|---|---|
| A1 | Everywhere | Blue links (`--blue` on dark) at 3.3:1 and red text at 3.5:1, below AA. Hard to read in a bright gym. | Accessibility | High | Fixed: text tokens `--blue-text` (about 6:1) and `--red-text`; fills keep the original colours |
| A2 | Everywhere | Muted grey text on raised surfaces (segmented controls, chips) at 3.9:1. | Accessibility | Medium | Fixed: `--dust` lightened to 4.6:1 on the lightest surface |
| A3 | Workout | "Finish" white on green at 3.1:1. | Accessibility | Medium | Fixed: dark text on green, 6:1 |
| A4 | Chips, tabs, small buttons | 36 px tall: Start buttons in Train, meal chips, cardio types, Day/Week, History/Exercises, amount chips, Apply. | Fitts / HIG | High | Fixed: all 44 px |
| A5 | Food amount | Slider only 16 px tall; the thumb is easy to miss with a thumb. | Fitts | High | Fixed: 44 px tall hit area |
| A6 | Workout | Exercise name link 28 px tall, note field 36 px, workout title 31 px. | Fitts | Medium | Fixed: 44 px |
| A7 | Workout | Weight "16.25" clipped in its box on 375 px phones after the RIR column grew. | Visibility | Medium | Fixed: wider weight column, smaller inputs under 380 px; checked at 360, 375, 390, 402, 430 |
| W1 | Workout | "Last time 15x15 @2 16.25x11 ..." line repeated the Last column right under it: two lines of noise above every table. | Minimalist design | Medium | Fixed: the line only shows for one-side exercises (they have no Last column) |
| W2 | Rest bar | "Next: Bench Press, set 2, 1..." truncated: the useful part (weight and reps) was cut. | Visibility of status | High | Fixed: the exercise name only appears when the next set is in another exercise ("Next: set 2, 16.25 x 11, RIR 2") |
| W3 | Workout | The go-up hint could not be dismissed. Filipe's first set is a lighter ramp set above the range on purpose, so the hint would show every session. | User control | Medium | Fixed: "Not now" hides it for this workout |
| W4 | Workout | Empty workouts were saved as "Evening workout" even when they were a routine; History and the rotation lost that. | Match with the real world | Low | Fixed: on finish, an empty workout with most exercises in common with a routine takes its name and link (your own names are kept) |
| F1 | Food add | "Search online" button next to the search field became redundant once search goes online by itself; it pushed the list down a row. | Minimalist design | Low | Fixed: removed; the keyboard Search key and the big "Search Open Food Facts" button still search on demand |
| F2 | Food amount | Amount chips unsorted (portion, last, 100 g). | Consistency | Low | Fixed: ascending |
| F3 | Food search | A failed online search said "Not saved: ...", but nothing was being saved. | Error messages | Medium | Fixed in v0.21.1: plain message with what to do |
| M1 | Me | "Daily food goals" led to Food with "Set them at the bottom": a hunt. | Recognition over recall | Medium | Fixed: opens the goals sheet directly (`#/food/goals`) |
| H1 | Home | Heading "This week" over "workouts in the last 7 days" while cardio counts Monday to Sunday. | Consistency | Low | Fixed: heading "Consistency" |
| T1 | Train | "Edit routines" and "New routine" links touching. | Aesthetic | Low | Fixed: spacing |

## Accepted, with reasons
- **Set table cells under 44 px wide** (set number 30 px, Last 37 px; all 44 px tall). They pass WCAG's 24 px minimum. Making them wider would shrink the weight and reps boxes, which are tapped on every set and matter more. Revisit if mis-taps show up in real use.
- **Done tick icon at 3.1:1** (white on green). It is a graphic, for which 3:1 is the requirement; the tick is also confirmed by the row turning green.
- **Rest bar over content**: it covers the bottom of any tab during a rest. Intentional: the timer must be visible everywhere; pages have bottom padding so nothing is unreachable.

## Recommendations for later (need real use first)
1. **Exercise names in Portuguese** for Filipe's routines (protocol names: "Supino reto", "Serrote", "Remada comboio"...). Names are data, shared by both people; done on request through an ops task, not in code.
2. **Sofia's profile** has no routines or goals; set it up when she has a plan, the same way as Filipe's.
3. **Workout screen in practice**: watch for mis-taps on RIR and set numbers, and whether the go-up hint is useful or noise for ramp sets. A per-exercise "first set is a ramp set" option could replace "Not now".
4. **Home**: once there are a few weeks of data, a single "this week" line (workouts, cardio, protein days) may say more than the 12-week bars.
5. **Light mode** for outdoor use if the dark theme is hard to read in daylight; the token system makes it a small change.
