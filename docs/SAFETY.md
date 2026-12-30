# Safety

## Flashing light

Light that flashes more than three times a second can start a seizure in people with photosensitive epilepsy; saturated red is
the worst case. The firmware has a limit that no scene, parameter or program can switch off:

- It adds the light of both LEDs, separately for red, green and blue, and counts rises of 10 % of the full light or more.
- After three rises within a second it holds back the next one until the second is over.
- It looks twice: at the scene at full scale, and at the light that really comes out, so that brightness and on / off count as well.
- Small sparkles on a single LED pass.

The scenes are made so that they do not need this limit at normal speed. The tests check both, for every scene and for extreme
parameters. This is a careful rule built after WCAG 2.3.1, not a medical certificate. Two boards side by side are two lights: the
limit works per board.

## Heat and current

- Above 70 C chip temperature the light goes down slowly, one percent a second, and comes back below 65 C.
- The factory limit is half of the full light. Full white takes about 32 mA (measured on one board).
- A closed tube has not been measured yet.

## A lamp that lies

A light that says "working" while nothing works is worse than no light. So states always end by themselves, a state is never saved
as the look of a lamp, and a program that dies leaves no picture behind.

A finger on the lamp may acknowledge, snooze, or bring a window to the front. It never approves an action of an agent, never
answers a permission question, never sends a message.

## Recovery

See "The way back" in [HARDWARE.md](HARDWARE.md).
