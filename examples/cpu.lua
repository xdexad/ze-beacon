-- The load of the computer: calm blue, busy green, hot red. The side breathes faster under load
local shown, phase, last = 0, 0, 0

function frame(t, i, n)
  if i == 0 then
    local load = sense.cpu() or 0
    shown = shown + (load - shown) * 0.05
    phase = phase + (t - last) * (0.15 + 0.6 * shown)
    last = t
  end
  local hue = 0.6 * (1 - shown)
  local breath = 0.5 - 0.5 * math.cos(2 * math.pi * (phase + i / n))
  return hsv(hue, 0.95, 0.35 + 0.5 * shown), hsv(hue, 0.95, 0.15 + 0.5 * breath)
end
