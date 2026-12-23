local ButtonDialog = require("ui/widget/buttondialog")
local Dispatcher = require("dispatcher")
local InfoMessage = require("ui/widget/infomessage")
local Menu = require("ui/widget/menu")
local NetworkMgr = require("ui/network/manager")
local TextViewer = require("ui/widget/textviewer")
local UIManager = require("ui/uimanager")
local WidgetContainer = require("ui/widget/container/widgetcontainer")
local Shelf = require("piupdates_shelf")
local T = require("ffi/util").template
local _ = require("gettext")

local PiUpdates = WidgetContainer:extend{ name = "piupdates" }

function PiUpdates:init()
    Shelf:recover()
    Dispatcher:registerAction("piupdates_open", { category = "none", event = "PiUpdatesOpen", title = _("Pi Updates"), general = true })
    self.ui.menu:registerToMainMenu(self)
end

function PiUpdates:addToMainMenu(menu_items)
    menu_items.piupdates = { text = _("Pi Updates"), sorting_hint = "more_tools", callback = function() self:onPiUpdatesOpen() end }
end

function PiUpdates:onPiUpdatesOpen()
    NetworkMgr:runWhenOnline(function() self:load(true) end)
    return true
end

-- Shows `text` while `work` runs.
local function busy(text, work)
    local info = InfoMessage:new{ text = text, dismissable = false }
    UIManager:show(info)
    UIManager:forceRePaint()
    UIManager:nextTick(function()
        local ok, err = pcall(work)
        UIManager:close(info)
        if not ok then UIManager:show(InfoMessage:new{ text = tostring(err), icon = "notice-warning" }) end
    end)
end

function PiUpdates:load(fresh)
    busy(_("Asking the Pi…"), function()
        local items, checked = Shelf:fetch(fresh)
        if not items then
            UIManager:show(InfoMessage:new{
                text = T(_("Couldn't reach the Pi. Is Tailscale connected?\n\n%1"), checked), icon = "notice-warning" })
            return
        end
        self.items, self.checked = items, checked
        self:showList()
    end)
end

local function describe(item)
    local status, version = Shelf:status(item)
    if status == "new" then return status, T(_("new: %1"), item.version) end
    if status == "error" then return status, version or _("not available") end
    if status == "update" then return status, T("%1 → %2", version, item.version) end
    return status, T("%1 ✓", version)
end

function PiUpdates:showList()
    local rows, updates = {}, {}
    for _i, item in ipairs(self.items) do
        local status, text = describe(item)
        if status == "update" then table.insert(updates, item) end
        table.insert(rows, {
            text = item.title or item.name, mandatory = text, bold = status == "update",
            callback = function() self:showItem(item) end,
        })
    end
    if #updates > 1 then
        table.insert(rows, 1, { text = T(_("Update all (%1)"), #updates), bold = true, callback = function() self:install(updates) end })
    end
    if self.menu then UIManager:close(self.menu) end
    self.menu = Menu:new{
        title = _("Pi Updates"),
        subtitle = type(self.checked) == "number" and T(_("Checked %1"), os.date("%d.%m. %H:%M", self.checked)) or nil,
        item_table = rows, is_borderless = true, is_popout = false, covers_fullscreen = true, single_line = true,
        close_callback = function() UIManager:close(self.menu); self.menu = nil end,
    }
    UIManager:show(self.menu)
end

function PiUpdates:showItem(item)
    local status, text = describe(item)
    local previous = Shelf:previousVersion(item)
    local lines = { item.title or item.name, text }
    if item.original then table.insert(lines, T(_("Your own version. The original is at %1."), item.original.version)) end
    if item.error then table.insert(lines, T(_("Last check: %1"), item.error)) end
    local dialog
    local function button(label, action)
        return { { text = label, callback = function() UIManager:close(dialog); action() end } }
    end
    local buttons = {}
    if status == "new" or status == "update" then
        table.insert(buttons, button(status == "new" and _("Install") or _("Update"), function() self:install({ item }) end))
    end
    if type(item.notes) == "string" and item.notes ~= "" then
        table.insert(buttons, button(_("What's new"), function()
            UIManager:show(TextViewer:new{ title = item.title or item.name, text = item.notes })
        end))
    end
    if previous then
        table.insert(buttons, button(T(_("Go back to %1"), previous), function()
            busy(_("Going back…"), function()
                local ok, err = Shelf:goBack(item)
                self:finish(ok and { item } or {}, ok and {} or { T("%1: %2", item.title or item.name, err) })
            end)
        end))
    end
    table.insert(buttons, button(_("Close"), function() end))
    dialog = ButtonDialog:new{ title = table.concat(lines, "\n"), title_align = "center", buttons = buttons }
    UIManager:show(dialog)
end

function PiUpdates:install(items)
    local done, failed = {}, {}
    local function step(i)
        local item = items[i]
        if not item then return self:finish(done, failed) end
        busy(T(_("Installing %1…"), item.title or item.name), function()
            local ok, installed, err = pcall(Shelf.install, Shelf, item)
            if ok and installed then
                table.insert(done, item)
            else
                table.insert(failed, T("%1: %2", item.title or item.name, ok and err or installed))
            end
            UIManager:nextTick(step, i + 1)
        end)
    end
    step(1)
end

function PiUpdates:finish(done, failed)
    if self.menu then self:showList() end
    if #failed > 0 then
        UIManager:show(InfoMessage:new{ text = _("Not changed:") .. "\n" .. table.concat(failed, "\n"), icon = "notice-warning" })
    end
    if #done > 0 then UIManager:askForRestart(_("Restart KOReader now to use the change?")) end
end

return PiUpdates
