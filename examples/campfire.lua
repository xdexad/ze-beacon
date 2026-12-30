-- A fire that crackles, each lamp a flame of its own
function frame(t, i, n)
  local heat = 0.55 + 0.45 * noise(t * 2.2, i) - 0.25 * noise(t * 7, i + 50)
  return hsv(0.02 + 0.05 * heat, 0.97, 0.35 + 0.6 * heat), hsv(0.01 + 0.03 * heat, 1, 0.2 + 0.5 * noise(t * 1.3, i + 9))
end
