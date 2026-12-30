-- A marble rolls over the desk and bounces at the ends
local trail = {}

function frame(t, i, n)
  local x = t * 3 % (2 * n)            -- there and back again
  if x > n then x = 2 * n - x end
  local d = math.abs(x - i - 0.5)
  local c = hsv(t / 20, 0.9, 1.15 - d)
  return dim(c, 1), dim(c, 0.6)
end
