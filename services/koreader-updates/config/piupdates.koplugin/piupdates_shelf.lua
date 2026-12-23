--[[
The part of Pi Updates without a screen: asks the Pi what it offers, and
swaps plugins and patches safely. The version before stays in
piupdates/previous, and an interrupted swap is undone at the next start.
]]

local Archiver = require("ffi/archiver")
local DataStorage = require("datastorage")
local LuaSettings = require("luasettings")
local ffiutil = require("ffi/util")
local json = require("json")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local ltn12 = require("ltn12")
local sha2 = require("ffi/sha2")
local socket = require("socket")
local socketutil = require("socketutil")
local util = require("util")

local BASE = DataStorage:getDataDir()
local WORK = BASE .. "/piupdates"
local PREVIOUS = WORK .. "/previous"
local STAGING = WORK .. "/staging"

local Shelf = {
    url = "https://kindle.pi.sniperoo.app",
    state = LuaSettings:open(DataStorage:getSettingsDir() .. "/piupdates.lua"),
}

-- ------------------------------------------------------------------ network
-- KOReader doesn't check certificates by default. What comes from here runs
-- as root, so this does: the chain, and that the name is the one we asked for.
local function certificateIsFor(cert, host)
    local names = ((cert:extensions() or {})["2.5.29.17"] or {}).dNSName or {}
    for _, name in ipairs(names) do
        name = name:lower()
        if name == host or (name:sub(1, 2) == "*." and host:match("^[^.]+(%..+)$") == name:sub(2)) then
            return true
        end
    end
    return false
end

local function checkedConnection()
    local https = require("ssl.https")
    local conn = https.tcp{ verify = "peer", cafile = "data/ca-bundle.crt" }()
    local connect = conn.connect
    function conn:connect(host, port)
        local result = connect(self, host, port)
        local cert = self.sock:getpeercertificate()
        if not cert or not certificateIsFor(cert, host:lower()) then
            self.sock:close()
            socket.try(nil, "certificate is for another name")
        end
        return result
    end
    return conn
end

function Shelf:get(path)
    local http = require("socket.http")
    local url = self.url .. path
    local secure = url:match("^https://") ~= nil
    if not secure and not url:match("^http://127%.0%.0%.1:%d+/") then return nil, "the address must start with https" end
    local chunks = {}
    socketutil:set_timeout(20, 120)
    local ok, code, headers, status = pcall(function()
        return socket.skip(1, http.request{
            url = url,
            redirect = false,
            headers = { ["Accept-Encoding"] = "identity" },
            sink = ltn12.sink.table(chunks),
            create = secure and checkedConnection or nil,
        })
    end)
    socketutil:reset_timeout()
    if not ok then return nil, tostring(code) end
    if not headers then return nil, tostring(status or code) end
    if code ~= 200 then return nil, "HTTP " .. tostring(code) end
    return table.concat(chunks)
end

function Shelf:fetch(fresh)
    local body, err = self:get("/manifest.json" .. (fresh and "?fresh=1" or ""))
    if not body then return nil, err end
    local ok, manifest = pcall(json.decode, body)
    if not ok or type(manifest) ~= "table" or type(manifest.items) ~= "table" then return nil, "unexpected answer" end
    local items = {}
    for _, item in ipairs(manifest.items) do
        local safe = type(item.name) == "string" and (item.kind == "plugin" and item.name:match("^[a-z0-9_]+$")
            or item.kind == "patch" and item.name:match("^%d+%-[%w_.-]+%.lua$"))
        if safe then
            if type(item.file) ~= "string" or not item.file:match("^[a-z0-9_]+%-%x+%.%a+$") then item.file = nil end
            table.insert(items, item)
        end
    end
    return items, manifest.checked
end

-- -------------------------------------------------------------- what is here
local function mode(path) return lfs.attributes(path, "mode") end

local function place(item, root)
    if item.kind == "patch" then return (root or BASE .. "/patches") .. "/" .. item.name end
    return (root or BASE .. "/plugins") .. "/" .. item.name .. ".koplugin"
end

local function sha256File(path)
    local body = util.readFromFile(path, "rb")
    return body and sha2.sha256(body)
end

local function versionAt(item, path)
    if not mode(path) then return nil end
    if item.kind == "patch" then return (sha256File(path) or "?"):sub(1, 7) end
    local meta = util.readFromFile(path .. "/_meta.lua", "rb") or ""
    return meta:match("%f[%w_]version%s*=%s*_?%(?%s*[\"']([^\"']+)[\"']") or "?"
end

local function plain(version) return (tostring(version):gsub("^v", "")) end

function Shelf:records(key) return self.state:readSetting(key, {}) end

-- "new", "update", "current" or "error", and the version on this device.
function Shelf:status(item)
    local path = place(item)
    local version = versionAt(item, path)
    local offered = item.file ~= nil
    if not version then return offered and "new" or "error", nil end
    if not offered then return "error", version end
    if item.kind == "patch" then return sha256File(path) == item.sha256 and "current" or "update", version end
    local record = self:records("installed")[item.name]
    -- A record only counts while the folder still holds what it describes.
    if record and record.meta_version == version then
        return record.sha256 == item.sha256 and "current" or "update", record.version
    end
    return plain(version) == plain(item.meta_version) and "current" or "update", version
end

function Shelf:previousVersion(item)
    local version = versionAt(item, place(item, PREVIOUS))
    if not version then return nil end
    local record = self:records("previous")[item.name]
    return record and record.meta_version == version and record.version or version
end

-- ------------------------------------------------------------------ swapping
local function remove(path)
    local kind = mode(path)
    if kind == "directory" then ffiutil.purgeDir(path) elseif kind then os.remove(path) end
    return not mode(path)
end

local function copyTree(from, to)
    if mode(from) ~= "directory" then return ffiutil.copyFile(from, to) == nil end
    util.makePath(to)
    for entry in lfs.dir(from) do
        if entry ~= "." and entry ~= ".." and not copyTree(from .. "/" .. entry, to .. "/" .. entry) then return false end
    end
    return true
end

local function unpack(item, zip_path)
    local folder = item.name .. ".koplugin/"
    local arc = Archiver.Reader:new()
    if not arc:open(zip_path) then return nil, "the download can't be opened" end
    for entry in arc:iterate() do
        if entry.mode == "file" then
            if entry.path:sub(1, #folder) ~= folder or entry.path:find("..", 1, true) then return nil, "unsafe path in the download" end
            local dest = STAGING .. "/" .. entry.path
            util.makePath(ffiutil.dirname(dest))
            local body = arc:extractToMemory(entry.path)
            if not body or not util.writeToFile(body, dest) then return nil, "could not unpack it (storage full?)" end
        end
    end
    arc:close()
    return true
end

-- Puts `fresh` in place; what was there becomes the previous version.
function Shelf:swap(item, fresh, record)
    local target, backup = place(item), place(item, PREVIOUS)
    util.makePath(ffiutil.dirname(target))
    util.makePath(PREVIOUS)
    local installed, previous = self:records("installed"), self:records("previous")
    local had = mode(target) ~= nil
    local parked = backup .. ".old"
    remove(parked)
    if had then
        if mode(backup) and not os.rename(backup, parked) then return nil, "could not move the previous version" end
        -- From here to the end, recover() can finish or undo it.
        self.state:saveSetting("swapping", { kind = item.kind, name = item.name })
        self.state:flush()
        if not os.rename(target, backup) then
            if mode(parked) then os.rename(parked, backup) end
            self.state:delSetting("swapping"):flush()
            return nil, "could not move the current version"
        end
    end
    if not os.rename(fresh, target) then
        self:recover()
        return nil, "could not put the new version in place"
    end
    if had then previous[item.name] = installed[item.name] end
    installed[item.name] = record
    self.state:delSetting("swapping")
    self.state:flush()
    remove(parked)
    return true
end

-- Undoes a swap that a crash or an empty battery cut short.
function Shelf:recover()
    local item = self.state:readSetting("swapping")
    if not item then return end
    local target, backup = place(item), place(item, PREVIOUS)
    if not mode(target) and mode(backup) then
        logger.warn("Pi Updates: undoing an interrupted update of", item.name)
        os.rename(backup, target)
        if mode(backup .. ".old") then os.rename(backup .. ".old", backup) end
    end
    self.state:delSetting("swapping"):flush()
end

function Shelf:download(item)
    remove(STAGING)
    util.makePath(STAGING)
    local body, err = self:get("/files/" .. item.file)
    if not body then return nil, err end
    if #body ~= item.size or sha2.sha256(body) ~= item.sha256 then return nil, "the download is damaged, try again" end
    local fresh = place(item, STAGING)
    if item.kind == "patch" then
        if not util.writeToFile(body, fresh) then return nil, "could not save it (storage full?)" end
        if not loadfile(fresh) then return nil, "the patch has an error in it" end
    else
        local zip_path = STAGING .. "/download.zip"
        if not util.writeToFile(body, zip_path) then return nil, "could not save it (storage full?)" end
        body = nil -- luacheck: ignore
        local ok, why = unpack(item, zip_path)
        os.remove(zip_path)
        if not ok then return nil, why end
        if not loadfile(fresh .. "/main.lua") or not loadfile(fresh .. "/_meta.lua") then return nil, "the plugin has an error in it" end
        for _, name in ipairs(item.keep or {}) do
            local mine = place(item) .. "/" .. name
            if mode(mine) then
                remove(fresh .. "/" .. name)
                if not copyTree(mine, fresh .. "/" .. name) then return nil, "could not keep " .. name end
            end
        end
    end
    return fresh
end

function Shelf:install(item)
    local fresh, err = self:download(item)
    local done
    if fresh then
        done, err = self:swap(item, fresh, { sha256 = item.sha256, version = item.version, meta_version = item.meta_version })
    end
    remove(STAGING)
    return done, err
end

-- Trades the current version for the previous one, so it can be undone too.
function Shelf:goBack(item)
    local backup = place(item, PREVIOUS)
    if not mode(backup) then return nil, "there is no previous version" end
    remove(STAGING)
    util.makePath(STAGING)
    local fresh = place(item, STAGING)
    if not os.rename(backup, fresh) then return nil, "could not move the previous version" end
    local record = self:records("previous")[item.name]
    local ok, err = self:swap(item, fresh, record)
    if not ok and mode(fresh) then os.rename(fresh, backup) end
    remove(STAGING)
    return ok, err
end

return Shelf
