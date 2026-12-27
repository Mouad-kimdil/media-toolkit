-- Loaded by mpv (see fitting.py): shows the subtitles that fit the video as soon as they are ready.
local path = os.getenv("TOOLKIT_FITTED")
local first, timer

mp.register_event("file-loaded", function() first = first or mp.get_property("sid") end)

timer = mp.add_periodic_timer(1, function()
    local file = first and path and io.open(path, "r")
    if not file then return end
    local subtitle, did = file:read("l"), file:read("l")
    file:close()
    timer:kill()
    -- not if somebody already chose other ones, or moved them
    local untouched = mp.get_property("sid") == first and math.abs(mp.get_property_number("sub-delay", 0)) < 0.01
    mp.commandv("sub-add", subtitle, untouched and "select" or "auto", "fits the sound")
    if untouched then mp.osd_message("Arabic subtitles fitted to the sound: " .. did, 5) end
end)
