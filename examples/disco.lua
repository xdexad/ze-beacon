-- Your own music lights: bass moves the colour, the beat moves the lamp that is brightest
local hue, at, was = 0, 0, 0

function frame(t, i, n)
  if i == 0 then
    local beat = sense.beat()
    if beat > 0.95 and was <= 0.95 then at = (at + 1) % n end
    was = beat
    hue = hue + 0.004 * sense.bass()
  end
  local v = i == at and 0.3 + 0.7 * sense.beat() or 0.15 + 0.4 * sense.mid()
  return hsv(hue + i / n * 0.3, 0.9, v), hsv(hue + 0.5, 0.8, 0.1 + 0.6 * sense.high())
end
