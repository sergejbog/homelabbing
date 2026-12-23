--[[
BookOrbit tidy-up for this Kindle (KOReader user patch, not part of the plugin,
so plugin updates leave it alone). Delete this file to undo everything in it.

1. Faster saves. The plugin keeps ~300 KB of cached pages inside KOReader's
   main settings file, which is rewritten on every save. The cache now lives in
   its own files under cache/bookorbit, written only when it changed.
2. Series as one entry. A list or Home shelf of one library shows each series
   once; a tap opens its books. "Recently added", a filter, a search and
   selecting books still use the plain list.
3. Each library remembers list or grid view by itself.
4. Fewer Home pages (HOME_PAGES).

It overrides parts of the plugin, so it only runs on the versions it was
tested with (TESTED). On any other version it does nothing and says so once.
]]

local HOME_PAGES = 2        -- the plugin's own number is 4
local GROUP_SERIES = true
local TESTED = { ["2.4.2"] = true }

local DataStorage = require("datastorage")
local LuaSettings = require("luasettings")
local lfs = require("libs/libkoreader-lfs")
local logger = require("logger")
local userpatch = require("userpatch")
local util = require("util")

local CACHE_DIR = DataStorage:getDataDir() .. "/cache/bookorbit"

-- ------------------------------------------------ 1. cache in its own files
local CACHE_KEYS = { "catalog_dashboard_cache", "catalog_detail_cache" }
local loaded, dirty = {}, {}

local function cacheFile(key) return CACHE_DIR .. "/tidy-" .. key .. ".lua" end

local function account(settings)
    return tostring(settings.server_url) .. "|" .. tostring(settings.username)
end

local function loadCache(settings, key)
    if loaded[key] then return end
    loaded[key] = true
    if settings[key] ~= nil then
        dirty[key] = true -- still in the main file from before this patch
        return
    end
    if not lfs.attributes(cacheFile(key), "mode") then return end
    local store = LuaSettings:open(cacheFile(key))
    if store:readSetting("account") == account(settings) then
        settings[key] = store:readSetting("value")
    end
end

local function saveCaches(settings)
    for _, key in ipairs(CACHE_KEYS) do
        if loaded[key] and settings[key] == nil then
            os.remove(cacheFile(key))
        elseif dirty[key] and util.makePath(CACHE_DIR) then
            local store = LuaSettings:open(cacheFile(key))
            store:saveSetting("account", account(settings))
            store:saveSetting("value", settings[key])
            store:flush()
        end
        dirty[key] = nil
    end
end

local flush = G_reader_settings.flush
G_reader_settings.flush = function(self, ...)
    local settings = self.data and self.data.bookorbit
    if type(settings) ~= "table" then return flush(self, ...) end
    local held = {}
    for _, key in ipairs(CACHE_KEYS) do
        if settings[key] ~= nil and not loaded[key] then loadCache(settings, key) end
        held[key], settings[key] = settings[key], nil
    end
    local ok, result = pcall(flush, self, ...)
    for key, value in pairs(held) do settings[key] = value end
    if not ok then error(result, 0) end
    return result
end

-- -------------------------------------------------------- 2. series grouping
local PAGE = 100            -- the most the server sends at once
local INDEX_MAX_AGE = 7 * 86400
local MEMORY_MAX_AGE = 600

-- The books of one library, series folded: { entries, books, series }.
-- Runs in the plugin's request subprocess, so it may take several requests.
local function buildEntries(books, ListData)
    local entries, by_series = {}, {}
    for _, book in ipairs(books) do
        local id = book.seriesId
        if id then
            local members = by_series[id]
            if not members then
                members = {}
                by_series[id] = members
                table.insert(entries, { series = id, members = members })
            end
            table.insert(members, book)
        else
            table.insert(entries, book)
        end
    end
    local series = 0
    for i, entry in ipairs(entries) do
        local members = entry.members
        if members and #members == 1 then
            entries[i] = members[1]
        elseif members then
            series = series + 1
            local first = members[1]
            local states, finished, reading = {}, 0, 0
            for j, book in ipairs(members) do
                states[j] = ListData.stateOf(book)
                if states[j] == "finished" then finished = finished + 1
                elseif states[j] == "reading" then reading = reading + 1 end
            end
            entries[i] = {
                id = first.id, title = first.seriesName, authors = first.authors, hasCover = first.hasCover,
                thumbnailUrl = first.thumbnailUrl, updatedAt = first.updatedAt, formats = first.formats,
                tidy_series = {
                    id = "series:" .. tostring(entry.series), seriesId = entry.series, title = first.seriesName,
                    count = #members, authorNames = first.authors, memberStates = states,
                    finishedCount = finished, readingCount = reading,
                    previewBooks = { members[1], members[2], members[3] },
                },
            }
        end
    end
    local keys = {}
    for _, entry in ipairs(entries) do
        local title = tostring(entry.title or "")
        local letter = ListData.letterOf(title)
        keys[entry] = (letter == "#" and "0" or "1" .. letter) .. "\1" .. title:lower() .. "\1" .. string.format("%09d", tonumber(entry.id) or 0)
    end
    table.sort(entries, function(a, b) return keys[a] < keys[b] end)
    return { entries = entries, books = #books, series = series }
end

local function indexFile(library) return CACHE_DIR .. "/tidy-library-" .. tostring(library) .. ".lua" end

local function signature(body)
    local ids = {}
    for i, book in ipairs(body.items or {}) do ids[i] = tostring(book.id) end
    return tostring(body.total) .. ":" .. table.concat(ids, ",")
end

local function readIndex(client, library)
    if not lfs.attributes(indexFile(library), "mode") then return nil end
    local store = LuaSettings:open(indexFile(library))
    if store:readSetting("account") ~= account(client) then return nil end
    local index = store:readSetting("index")
    if type(index) ~= "table" or type(index.entries) ~= "table" then return nil end
    return index, store:readSetting("signature"), store:readSetting("saved_at") or 0
end

local function writeIndex(client, library, index, sign)
    if not util.makePath(CACHE_DIR) then return end
    local store = LuaSettings:open(indexFile(library))
    store:saveSetting("account", account(client))
    store:saveSetting("signature", sign)
    store:saveSetting("saved_at", os.time())
    store:saveSetting("index", index)
    store:flush()
end

-- A long library is read in full only when it changed; how far each series is
-- read comes fresh from the series list, in one request.
local function refreshProgress(client, index)
    local body = client:catalogSection("series", { size = PAGE })
    local by_id = {}
    for _, row in ipairs(type(body) == "table" and body.items or {}) do by_id[tostring(row.seriesId)] = row end
    for _, entry in ipairs(index.entries) do
        local mine = entry.tidy_series
        local row = mine and by_id[tostring(mine.seriesId)]
        if row and tonumber(row.count) == mine.count then
            mine.memberStates = row.memberStates or mine.memberStates
            mine.finishedCount = row.finishedCount or mine.finishedCount
            mine.readingCount = row.readingCount or mine.readingCount
        end
    end
end

local function fetchLibrary(client, books_request, library, ListData)
    local function page(number)
        return books_request(client, { libraryId = library, sort = "series", order = "asc", page = number, size = PAGE })
    end
    local first, err = page(1)
    if not first then return nil, err end
    local sign = signature(first)
    local total = tonumber(first.total) or #(first.items or {})
    if total > PAGE then
        local index, saved_sign, saved_at = readIndex(client, library)
        if index and saved_sign == sign and os.time() - saved_at < INDEX_MAX_AGE then
            refreshProgress(client, index)
            return index
        end
    end
    local books, seen = {}, {}
    local function add(body)
        local added = 0
        for _, book in ipairs(body.items or {}) do
            if not seen[book.id] then
                seen[book.id] = true
                table.insert(books, book)
                added = added + 1
            end
        end
        return added
    end
    add(first)
    local number = 1
    while #books < total do
        number = number + 1
        local body, page_err = page(number)
        if not body then return nil, page_err end
        if add(body) == 0 then break end
    end
    local index = buildEntries(books, ListData)
    writeIndex(client, library, index, sign)
    return index
end

local function groupable(params)
    if not GROUP_SERIES or not params or not params.libraryId then return false end
    for key in pairs(params) do
        if key ~= "libraryId" and key ~= "sort" and key ~= "order" and key ~= "page" and key ~= "offset"
            and key ~= "size" and key ~= "buckets" then return false end
    end
    return params.sort == nil or params.sort == "title" or params.sort == "series"
end

local function patchCatalog(Catalog, Api, ListView, ListData)
    local Trapper = require("ui/trapper")
    local cloneParams = require("bookorbit_catalog_util").cloneParams
    local Capabilities = require("bookorbit_capabilities")
    local books_request = Api.catalogBooks

    -- Home shelves ask for a library with no order, which lists always send.
    Api.catalogBooks = function(client, params)
        if groupable(params) and params.order == nil and params.offset == nil and params.page == 1 then
            local ok, index = pcall(fetchLibrary, client, books_request, params.libraryId, ListData)
            if ok and index then
                local items = {}
                for i = 1, math.min(params.size or 12, #index.entries) do items[i] = index.entries[i] end
                return { items = items, total = index.books, page = 1, size = params.size }
            end
        end
        return books_request(client, params)
    end

    local fetchBookPage = Catalog.fetchBookPage
    Catalog.fetchBookPage = function(self, params, title, push)
        if push ~= false then self.tidy_plain = nil end
        if self.tidy_plain or not groupable(params) then return fetchBookPage(self, params, title, push) end
        self:listEnsureCapabilities()
        -- Unknown means unreachable: the saved list below can still be shown.
        local known = Capabilities.cached(self.client) ~= nil
        if known and not self:listsSupported() then return fetchBookPage(self, params, title, push) end

        local library = params.libraryId
        self.tidy_libraries = self.tidy_libraries or {}
        local held = self.tidy_libraries[library]
        local turning = push == false and not self.tidy_refresh
            and (params.offset ~= nil or (held ~= nil and held.offline_at ~= nil))
        self.tidy_refresh = nil
        local offline_at
        if not (turning and held and os.time() - held.at < MEMORY_MAX_AGE) then
            local index, err = self:fetch(title and require("ffi/util").template(require("gettext")("Opening %1…"), title), function()
                return fetchLibrary(self.client, books_request, library, ListData)
            end)
            if not index then
                if err == "cancelled" then return end
                local saved, _sign, saved_at = readIndex(self.client, library)
                if not saved or (type(err) == "number" and err < 500) then return fetchBookPage(self, params, title, push) end
                index, offline_at = saved, saved_at
            end
            held = { index = index, at = os.time(), offline_at = offline_at }
            self.tidy_libraries[library] = held
        end

        local query = cloneParams(params)
        query.sort = query.sort or "title"
        query.order = self:effectiveOrder(query)
        self.tidy_view_library = library
        query.size = self:listBookPageSize(query)
        self.tidy_view_library = nil
        local all = held.index.entries
        if query.order == "desc" then
            local reversed = {}
            for i = #all, 1, -1 do table.insert(reversed, all[i]) end
            all = reversed
        end
        local offset = query.offset or ((query.page or 1) - 1) * query.size
        if offset >= #all then offset = 0 end
        query.offset = nil
        query.page = math.floor(offset / query.size) + 1
        local items, buckets, seen = {}, {}, {}
        for i = offset + 1, math.min(#all, offset + query.size) do table.insert(items, all[i]) end
        for i, entry in ipairs(all) do
            local letter = ListData.letterOf(entry.title)
            if not seen[letter] then
                seen[letter] = true
                table.insert(buckets, { key = letter, index = i - 1 })
            end
        end
        self.tidy_next = { books = held.index.books, series = held.index.series }
        self:showBookPage({ items = items, total = #all, page = query.page, size = query.size, offset = offset, buckets = buckets },
            query, title or require("gettext")("Books"), push ~= false, { complete = true, offline_saved_at = held.offline_at })
        self.tidy_next = nil
    end

    local switchTo = Catalog.switchTo
    Catalog.switchTo = function(self, title, item_table, context, push)
        if self.tidy_next and context and context.kind == "books" then context.tidy = self.tidy_next end
        return switchTo(self, title, item_table, context, push)
    end

    local refreshCurrent = Catalog.refreshCurrent
    Catalog.refreshCurrent = function(self, ...)
        self.tidy_refresh = true
        return refreshCurrent(self, ...)
    end

    local listHeader = Catalog.listHeader
    Catalog.listHeader = function(self, kind, context)
        local header = listHeader(self, kind, context)
        if context.tidy and not self:isBulkSelectionActive() then
            header.sub = ListData.bookCount(context.tidy.books)
            if context.tidy.series > 0 then header.sub = header.sub .. " · " .. tostring(context.tidy.series) .. " series" end
        end
        return header
    end

    -- The library button says which library this is.
    local listToolbar = Catalog.listToolbar
    Catalog.listToolbar = function(self, kind, context)
        local buttons = listToolbar(self, kind, context)
        for _, button in ipairs(context.tidy and buttons or {}) do
            if button.key == "tb-library" and context.title then button.label = context.title end
        end
        return buttons
    end

    -- List or grid, per library.
    local function viewKey(self)
        local context = self.current_context or {}
        local library = self.tidy_view_library or (context.tidy and context.params and context.params.libraryId)
        return library and "library-" .. tostring(library) or nil
    end
    local listView, listSetView = Catalog.listView, Catalog.listSetView
    Catalog.listView = function(self, kind)
        local key = (kind or self:listKind()) == "books" and viewKey(self)
        local view = key and (self.settings.catalog_list_views or {})[key]
        if view == "list" or view == "grid" then return view end
        return listView(self, kind)
    end
    Catalog.listSetView = function(self, view)
        local key = self:listKind() == "books" and viewKey(self)
        if not key or (view ~= "list" and view ~= "grid") then return listSetView(self, view) end
        if self:listView("books") == view then return end
        local views = self.settings.catalog_list_views or {}
        views[key] = view
        self:persistSetting("catalog_list_views", views)
        self:listReload({ page_from_index = self:listStart(self.current_context) })
    end

    local function openSeries(self, library, series)
        return self:loadBooks({ libraryId = library, seriesId = series.seriesId, sort = "series" }, series.title, true)
    end

    -- Selecting and downloading work on single books, so they get the plain list.
    local NEEDS_PLAIN = { ["select-start"] = true, ["download-actions"] = true }
    local listRun = Catalog.listRun
    Catalog.listRun = function(self, action, region, hold)
        local context = self.current_context or {}
        if context.tidy and NEEDS_PLAIN[action.kind] and not hold then
            local params = cloneParams(context.params or {})
            params.page, params.offset, params.size = nil, nil, nil
            self:runConnected(function()
                self.tidy_plain = true
                self:fetchBookPage(params, context.title, false)
                if self.current_context and not self.current_context.tidy then listRun(self, action, region, hold) end
            end)
            return
        end
        local series = action.book and action.book.tidy_series
        if series then return openSeries(self, context.params and context.params.libraryId, series) end
        return listRun(self, action, region, hold)
    end

    local boardRun = Catalog.boardRun
    Catalog.boardRun = function(self, action, tile)
        if action.kind == "detail" and action.list then
            for _, book in ipairs(action.list.books or {}) do
                if book.id == action.book_id and book.tidy_series then
                    local params = tile and tile.item and tile.item.props and tile.item.props.params
                    return openSeries(self, params and params.libraryId, book.tidy_series)
                end
            end
        end
        return boardRun(self, action, tile)
    end

    local listThumbnailBooks = Catalog.listThumbnailBooks
    Catalog.listThumbnailBooks = function(self, kind, context)
        local out = {}
        for _, book in ipairs(listThumbnailBooks(self, kind, context)) do
            if book.tidy_series then
                for _, preview in ipairs(book.tidy_series.previewBooks or {}) do
                    if preview.hasCover ~= false then table.insert(out, preview) end
                end
            else
                table.insert(out, book)
            end
        end
        return out
    end

    local bookRow, bookCell = ListView.bookRow, ListView.bookCell
    ListView.bookRow = function(w, hh, book, o)
        if book.tidy_series then return ListView.seriesRow(w, hh, book.tidy_series) end
        return bookRow(w, hh, book, o)
    end
    ListView.bookCell = function(g, book, o)
        if book.tidy_series then return ListView.seriesCell(g, book.tidy_series) end
        return bookCell(g, book, o)
    end

    -- Part 1, the catalog's side: read the cache when it is first needed and
    -- leave writing it to the next save point.
    local detailCache, dashboardCache = Catalog.detailCache, Catalog.dashboardCache
    Catalog.detailCache = function(self) loadCache(self.settings, "catalog_detail_cache"); return detailCache(self) end
    Catalog.dashboardCache = function(self) loadCache(self.settings, "catalog_dashboard_cache"); return dashboardCache(self) end
    local persistSetting = Catalog.persistSetting
    Catalog.persistSetting = function(self, key, value)
        if key == "catalog_detail_cache" or key == "catalog_dashboard_cache" then
            loaded[key], dirty[key] = true, true
            self.settings[key] = value
            return
        end
        return persistSetting(self, key, value)
    end
    local onCloseWidget = Catalog.onCloseWidget
    Catalog.onCloseWidget = function(self, ...)
        saveCaches(self.settings)
        if onCloseWidget then return onCloseWidget(self, ...) end
    end
end

-- ------------------------------------------------------------------ install
local done = false
userpatch.registerPatchPluginFunc("bookorbit", function(plugin)
    if done then return end
    done = true
    local main = util.readFromFile(plugin.path .. "/main.lua", "rb") or ""
    local version = main:match('PLUGIN_VERSION%s*=%s*"([^"]+)"') or "?"
    if not TESTED[version] then
        logger.warn("BookOrbit tidy: off, not tested with plugin version", version)
        if G_reader_settings:readSetting("bookorbit_tidy_off_for") ~= version then
            G_reader_settings:saveSetting("bookorbit_tidy_off_for", version)
            local UIManager = require("ui/uimanager")
            UIManager:scheduleIn(3, function()
                UIManager:show(require("ui/widget/infomessage"):new{
                    text = "BookOrbit was updated to " .. version .. ". Series grouping is off until its patch is updated too.",
                })
            end)
        end
        return
    end
    local ok, err = pcall(function()
        local clearAccountCaches = plugin.clearAccountCaches
        if clearAccountCaches then
            plugin.clearAccountCaches = function(self, ...)
                for _, key in ipairs(CACHE_KEYS) do loaded[key] = true end
                local result = clearAccountCaches(self, ...)
                saveCaches(self.settings)
                return result
            end
        end
        local onFlushSettings = plugin.onFlushSettings
        plugin.onFlushSettings = function(self, ...)
            if self.settings then saveCaches(self.settings) end
            if onFlushSettings then return onFlushSettings(self, ...) end
        end
        require("bookorbit_board_store").PAGE_COUNT = HOME_PAGES
        patchCatalog(require("bookorbit_catalog"), require("bookorbit_api"), require("bookorbit_list_view"), require("bookorbit_list_data"))
    end)
    if ok then logger.info("BookOrbit tidy: patch applied")
    else logger.warn("BookOrbit tidy: patch failed, the plugin runs unpatched", err) end
end)
