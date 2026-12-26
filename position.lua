-- Loaded by mpv (see position.py): writes "seconds duration" to a file while a video plays.
local path = os.getenv("TOOLKIT_POSITION")

local function save()
    local position, duration = mp.get_property_number("time-pos"), mp.get_property_number("duration")
    if not path or not position then return end
    local file = io.open(path, "w")
    if file then
        file:write(string.format("%.1f %.1f", position, duration or 0))
        file:close()
    end
end

mp.add_periodic_timer(5, save)
mp.add_hook("on_unload", 50, save)
mp.register_event("end-file", function(event)
    if event.reason == "eof" and path then
        local file = io.open(path, "r")
        local _, duration = (file and file:read("a") or ""):match("(%S+) (%S+)")
        if file then file:close() end
        file = duration and io.open(path, "w")
        if file then
            file:write(duration .. " " .. duration)
            file:close()
        end
    end
end)
