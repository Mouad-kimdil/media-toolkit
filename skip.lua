-- Loaded by mpv (see skip_songs.py): jumps over the opening and ending songs of an anime.
-- The file has one song per line: kind, first and last second, length of the video they were measured in.
local path, automatic = os.getenv("TOOLKIT_SKIP"), os.getenv("TOOLKIT_SKIP_HOW") ~= "key"
local LONGEST_SHIFT = 20 -- seconds; with a bigger difference it is another version of the episode
local songs, inside, skipped, came_from

local function read(duration)
    local file = io.open(path, "r")
    if not file then return end
    songs = {}
    for line in file:lines() do
        local kind, first, last, length = line:match("^(%S+) (%S+) (%S+) (%S+)$")
        local shift = length and duration - length
        if shift and math.abs(shift) <= LONGEST_SHIFT then
            table.insert(songs, {
                name = kind:find("op") and "opening" or "ending",
                first = math.max(0, first + shift), last = math.min(last + shift, duration),
                automatic = automatic and not kind:find("mixed"), -- "mixed": the story goes on during the song
            })
        end
    end
    file:close()
end

local function song_at(position)
    for _, song in ipairs(songs or {}) do
        if position >= song.first and position < song.last - 3 then return song end
    end
end

local function skip(song, position)
    skipped, came_from, song.done = song, position, true
    mp.commandv("seek", song.last, "absolute", "exact")
    mp.osd_message("Skipped the " .. song.name .. "   (k = go back)", 5)
end

local function look()
    local position, duration = mp.get_property_number("time-pos"), mp.get_property_number("duration")
    if not position or not duration or duration <= 0 then return end
    if not songs then read(duration) end
    local song = song_at(position)
    if song and song ~= inside and not song.done then
        if song.automatic then
            skip(song, position)
        else
            mp.osd_message("k = skip the " .. song.name, 8)
        end
    end
    inside = song
end

mp.add_periodic_timer(0.5, look)
mp.add_key_binding("k", "skip-song", function()
    local position = mp.get_property_number("time-pos")
    local song = position and song_at(position)
    if song then
        skip(song, position)
    elseif skipped and position and position >= skipped.last - 1 and position < skipped.last + 15 then
        mp.commandv("seek", came_from, "absolute", "exact")
        skipped = nil
    end
end)
mp.register_event("start-file", function() songs, inside, skipped = nil, nil, nil end)
