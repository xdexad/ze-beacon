-- The battery as a bar over all lamps: green, amber, red. While it charges, light runs along it
function frame(t, i, n)
  local level = sense.battery()
  if not level then return dim("violet", 0.3) end
  local fill = math.min(math.max(level * n - i, 0), 1)
  local c = hsv(0.36 * level, 1, 0.12 + 0.7 * fill)
  if sense.charging() and level < 0.99 then
    local run = (t * 0.5 * n) % (n * 1.5)
    c = mix(c, "white", 0.4 * math.max(0, 1 - math.abs(run - i)))
  end
  return c, dim(c, 0.6)
end
