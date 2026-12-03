-- SPDX-License-Identifier: GPL-3.0-or-later
local _, ns = ...
local TEMPLATE = "QuestLitePinTemplate"
local LIMIT, BUDGET_MS = 750, 4
local map, provider, worker, pendingAt, job, refreshAfterScan
local runner = CreateFrame("Frame")
runner:Hide()

QuestLitePinMixin = CreateFromMixins(MapCanvasPinMixin)
local Pin = QuestLitePinMixin
local labels = {pickup = "Quest pickup", turnin = "Ready to turn in"}
local priorities = {pickup = 2, turnin = 3}
local colors = {pickup = {1, .78, .12}, turnin = {.35, 1, .45}}
local tooltip, hoveredPin
local displayed, displayedMapID = {}, nil
local cache, cacheClock, contextRevision = {}, 0, 0
local displayedStateKey
local combatDeferred = false
local invalidatingEvents = {QUEST_TURNED_IN=true, PLAYER_LEVEL_UP=true,
    PLAYER_ENTERING_WORLD=true, SKILL_LINES_CHANGED=true, UPDATE_FACTION=true,
    SPELLS_CHANGED=true, QUEST_DATA_LOAD_RESULT=true, BAG_UPDATE_DELAYED=true, FORCE_REFRESH=true}
local icons = {pickup = "Interface\\GossipFrame\\AvailableQuestIcon",
    turnin = "Interface\\GossipFrame\\ActiveQuestIcon"}
local atlases = {pickup = "QuestNormal", turnin = "QuestTurnin"}
local repeatableAtlases = {pickup = "Recurringavailablequesticon", turnin = "Recurringactivequesticon"}

function ns.SetMarkerIcon(texture, kind, quests)
    local repeatable = false
    for _, entry in pairs(quests or {}) do
        if entry.kind == kind then
            if not entry.repeatable then repeatable = false; break end
            repeatable = true
        end
    end
    local atlas = repeatable and repeatableAtlases[kind] or atlases[kind]
    local nativeAtlas = texture.SetAtlas and C_Texture and ns.Safe(C_Texture.GetAtlasInfo, atlas)
    -- Reset pooled textures when a mixed group changes back to a regular quest.
    texture:SetDesaturated(repeatable and not nativeAtlas or false)
    if repeatable and not nativeAtlas then texture:SetVertexColor(.2, .65, 1)
    else texture:SetVertexColor(1, 1, 1) end
    if nativeAtlas then
        texture:SetAtlas(atlas, false)
    else
        texture:SetTexture(icons[kind])
    end
end

local function GetTooltip()
    if not tooltip then
        tooltip = CreateFrame("GameTooltip", "QuestLiteTooltip", UIParent, "GameTooltipTemplate")
        tooltip:SetClampedToScreen(true)
        tooltip:SetFrameStrata("TOOLTIP")
        tooltip:EnableMouse(false)
        if tooltip.SetBackdropColor then tooltip:SetBackdropColor(.025, .03, .04, .98) end
        if tooltip.SetBackdropBorderColor then tooltip:SetBackdropBorderColor(1, .78, .12, 1) end
        tooltip:RegisterEvent("MODIFIER_STATE_CHANGED")
        tooltip:SetScript("OnEvent", function()
            if hoveredPin then ns.ShowMarkerTooltip(hoveredPin) end
        end)
    end
    return tooltip
end

function Pin:OnLoad()
    self.isWorldMapPin = true
    self:UseFrameLevelType("PIN_FRAME_LEVEL_AREA_POI")
    self:SetSize(22, 22)
    self:EnableMouse(true)
    self:EnableMouseWheel(false)
    self:HookScript("OnMouseUp", ns.MarkerMouseUp)
    self.Count:SetFont(STANDARD_TEXT_FONT or "Fonts\\FRIZQT__.TTF", 11, "OUTLINE")
    self:SetScalingLimits(1, 1, 1)
end

function Pin:UpdateData(data)
    self.data = data
    self.ids = {}
    for id in pairs(data.quests) do self.ids[#self.ids + 1] = id end
    table.sort(self.ids)
    ns.SetMarkerIcon(self.Icon, data.kind, data.quests)
    self.Count:SetText(#self.ids > 1 and tostring(#self.ids) or "")
    if self.pinX ~= data.x or self.pinY ~= data.y then
        self:SetPosition(data.x, data.y)
        self.pinX, self.pinY = data.x, data.y
    end
end

function Pin:OnAcquired(data)
    self:UpdateData(data)
end

function Pin:OnReleased()
    if hoveredPin == self then
        if tooltip then tooltip:Hide() end
        hoveredPin = nil
    end
    self.data, self.ids, self.selectedID = nil, nil, nil
    self.pinX, self.pinY = nil, nil
    MapCanvasPinMixin.OnReleased(self)
end

function Pin:OnMouseEnter()
    if not self.data or not self.ids or #self.ids == 0 then return end
    hoveredPin = self
    local tip = GetTooltip()
    tip:SetOwner(self, "ANCHOR_CURSOR")
    local shift = IsShiftKeyDown and IsShiftKeyDown()
    local groups, names, locationHints = {}, {}, {}
    for _, id in ipairs(self.ids) do
        local entry = self.data.quests[id]
        local name = entry.label ~= "" and entry.label or labels[entry.kind]
        if not groups[name] then groups[name] = {}; names[#names + 1] = name end
        groups[name][#groups[name] + 1] = id
    end
    table.sort(names)
    for index, name in ipairs(names) do
        if index > 1 then tip:AddLine(" ") end
        if index == 1 and not shift then
            tip:AddDoubleLine(name, "Hold Shift", .2, 1, .2, .55, .55, .55)
        else
            tip:AddLine(name, .2, 1, .2, true)
        end
        local ids = groups[name]
        table.sort(ids, function(a, b)
            local left, right = ns.GetQuestSummary(a), ns.GetQuestSummary(b)
            if left.level ~= right.level then return left.level < right.level end
            if left.name ~= right.name then return left.name < right.name end
            return a < b
        end)
        for _, id in ipairs(ids) do
            local entry = self.data.quests[id]
            local summary = ns.GetQuestSummary(id)
            local color = GetQuestDifficultyColor and GetQuestDifficultyColor(summary.level)
            local status = entry.kind == "turnin" and "Complete" or entry.confirmed and "Available"
                or entry.dropStarter == "writ" and "Use writ"
                or entry.dropStarter == "destination" and "Item quest destination"
                or entry.dropStarter and "Item drop" or ns.db.filterAvailable and "Pickup" or "Unfiltered"
            if summary.classification then status = summary.classification .. " | " .. status end
            if summary.repeatable then status = "Repeatable | " .. status end
            tip:AddDoubleLine(string.format("[%d] %s", summary.level, summary.name), status,
                color and color.r or 1, color and color.g or .85, color and color.b or .2,
                .75, .75, .75)
            if entry.zone then tip:AddLine("  " .. entry.zone, .65, .7, .75) end
            if entry.dropStarter == "destination" then
                tip:AddLine("Turn-in location; obtain the zone-wide quest-starting drop first.", .65, .8, 1, true)
            elseif entry.dropStarter == "writ" then
                tip:AddLine("Delivery location; use the writ item in your bags to start this quest.", .65, .8, 1, true)
            end
            local locationHint=ns.GetQuestLocationHint(id,entry.kind)
            if locationHint and not locationHints[locationHint] and not (shift and summary.availabilityNote==locationHint) then
                tip:AddLine(locationHint,.65,.8,1,true)
                locationHints[locationHint]=true
            end
            if shift then
                if entry.dropStarter == true then
                    tip:AddLine("Possible source area; obtain the quest-starting item first.", .65, .8, 1, true)
                end
                ns.ShowQuestDetails(tip, id, true)
                tip:AddLine(string.format("  Location: %.1f, %.1f", entry.x * 100, entry.y * 100), .65, .7, .75)
            end
        end
    end
    if not shift then
        for _, id in ipairs(self.ids) do
            if self.data.quests[id].kind == "pickup" then
                tip:AddLine("Click: prerequisites  |  Right-click: hide", .65, .8, 1, true)
                break
            end
        end
    end
    tip:Show()
end

function Pin:OnMouseLeave()
    if hoveredPin == self then
        if tooltip then tooltip:Hide() end
        hoveredPin = nil
    end
end

-- Plain minimap frames share the tooltip renderer, without map-canvas methods
-- or XML inheritance. Their mouse scripts are attached explicitly at creation.
ns.ShowMarkerTooltip = Pin.OnMouseEnter
ns.HideMarkerTooltip = Pin.OnMouseLeave
function ns.IsMarkerHovered(pin) return hoveredPin == pin end

local function DeferForCombat()
    combatDeferred = true
    worker, job, pendingAt, refreshAfterScan = nil, nil, nil, nil
    runner:Hide()
    -- Do not acquire/release MapCanvas pins in combat: acquisition configures
    -- protected mouse-button passthrough. Hide our existing unprotected frames
    -- rather than leaving markers from the wrong map visible.
    for _, data in pairs(displayed) do if data.pin then data.pin:Hide() end end
    if hoveredPin and hoveredPin.isWorldMapPin then
        if tooltip then tooltip:Hide() end
        hoveredPin = nil
    end
    ns.mapStatus = "World-map quest markers refresh after combat."
    if map and map.QuestLiteStatus then map.QuestLiteStatus:SetText(ns.mapStatus) end
end

local function Clear()
    if InCombatLockdown() then DeferForCombat(); return end
    worker, job = nil, nil
    if hoveredPin and hoveredPin.isWorldMapPin then
        if tooltip then tooltip:Hide() end
        hoveredPin = nil
    end
    for _, data in pairs(displayed) do data.pin = nil end
    displayed, displayedMapID, displayedStateKey = {}, nil, nil
    if map then map:RemoveAllPinsByTemplate(TEMPLATE) end
end

local function Publish(snapshot, stateKey)
    if InCombatLockdown() then DeferForCombat(); return end
    for key, old in pairs(displayed) do
        if not snapshot.pins[key] then map:RemovePin(old.pin); old.pin = nil end
    end
    for key, data in pairs(snapshot.pins) do
        local old = displayed[key]
        if old and old.pin then
            data.pin = old.pin
            data.pin:UpdateData(data)
        else
            data.pin = map:AcquirePin(TEMPLATE, data)
        end
    end
    displayed, displayedMapID, displayedStateKey = snapshot.pins, snapshot.mapID, stateKey
    if hoveredPin then ns.ShowMarkerTooltip(hoveredPin) end
    ns.mapStatus = string.format("Map %d: %d markers", snapshot.mapID, snapshot.count)
    map.QuestLiteStatus:SetText("QuestLite: ! Pickups  |  ? Turn-ins  |  Hold Shift for details")
end

local function StateKey()
    return tostring(contextRevision) .. ":" .. ns.GetMapStateKey()
end
ns.GetCurrentMapStateKey = StateKey

local function Remember(snapshot)
    cacheClock = cacheClock + 1
    snapshot.used, snapshot.cells = cacheClock, nil
    cache[snapshot.mapID] = snapshot
    local count, oldestID, oldestTime = 0, nil, math.huge
    for id, entry in pairs(cache) do
        count = count + 1
        if entry.used < oldestTime then oldestID, oldestTime = id, entry.used end
    end
    if count > 4 then cache[oldestID] = nil end
end

local function Start()
    worker, job = nil, nil
    if not map:IsShown() or not ns.db.map then Clear(); runner:Hide(); return end
    local mapID = map:GetMapID()
    if displayedMapID ~= mapID then Clear() end
    local info = mapID and C_Map.GetMapInfo(mapID)
    -- BuildMap projects zone coordinates through the native continent rectangles.
    if not info or (info.mapType and info.mapType < 2) then
        ns.mapStatus = "Open a continent or zone map to see quest locations."
        map.QuestLiteStatus:SetText(ns.mapStatus)
        runner:Hide()
        return
    end
    job = { count = 0, clustered = 0, pins = {}, cells = {}, dropSources = {}, mapID = mapID, stateKey = StateKey() }
    local current = job
    local function Emit(id, kind, label, x, y, confirmed, zone, sourceX, sourceY, dropStarter)
        local key = math.floor(x * 1000 + .5) .. ":" .. math.floor(y * 1000 + .5)
        local data = current.pins[key]
        local cellX, cellY = math.floor(x / .01), math.floor(y / .01)
        local best = 1
        local sources
        if dropStarter then
            local sourceKey = id .. ":" .. (zone or tostring(current.mapID))
            sources = current.dropSources[sourceKey]
            if not sources then sources = {}; current.dropSources[sourceKey] = sources end
            local nearest, distance
            for _, candidate in ipairs(sources) do
                -- Compare in source-zone coordinates so continent zoom does not
                -- collapse a whole zone differently from its local map.
                local dx = (candidate.sourceX - (sourceX or x))
                local dy = (candidate.sourceY - (sourceY or y))
                local d = dx * dx + dy * dy
                if not distance or d < distance then nearest, distance = candidate, d end
            end
            if nearest and (distance < .18 * .18 or #sources >= 3) then
                data = nearest.pin
                data.clustered = true
                current.clustered = current.clustered + 1
            end
        end
        if not data then
            for dx = -1, 1 do
                for dy = -1, 1 do
                    for _, candidate in ipairs(current.cells[(cellX + dx) .. ":" .. (cellY + dy)] or {}) do
                        local distance = ((candidate.x - x) / .01)^2 + ((candidate.y - y) / .01)^2
                        if distance < best then data, best = candidate, distance end
                    end
                end
            end
            if data then data.clustered = true; current.clustered = current.clustered + 1 end
        end
        if not data and current.count >= LIMIT then
            -- Keep every quest represented without allocating unlimited frames.
            -- Dense overflow goes to the nearest marker, with exact source
            -- coordinates and paged details in its tooltip.
            local bestDistance = math.huge
            for _, candidate in pairs(current.pins) do
                local distance = (candidate.x - x)^2 + (candidate.y - y)^2
                if distance < bestDistance then data, bestDistance = candidate, distance end
            end
            data.clustered = true
            current.clustered = current.clustered + 1
        end
        if not data then
            data = { kind = kind, x = x, y = y, quests = {} }
            current.pins[key] = data
            current.count = current.count + 1
            local cell = cellX .. ":" .. cellY
            current.cells[cell] = current.cells[cell] or {}
            table.insert(current.cells[cell], data)
        end
        if priorities[kind] > priorities[data.kind] then
            data.kind = kind
        end
        if sources then
            local known = false
            for _, source in ipairs(sources) do if source.pin == data then known = true; break end end
            if not known then sources[#sources + 1] = {pin = data, sourceX = sourceX or x, sourceY = sourceY or y} end
        end
        if not data.quests[id] then
            data.quests[id] = {kind = kind, label = label or "", x = sourceX or x,
                y = sourceY or y, zone = zone, confirmed = confirmed,
                dropStarter = dropStarter,
                repeatable = ns.GetQuestSummary(id).repeatable}
        end
        if kind == "pickup" then data.hasPickup = true end
    end
    local cycleStart, operations = debugprofilestop(), 0
    local function Checkpoint()
        operations = operations + 1
        if operations >= 2048 or (operations % 16 == 0 and debugprofilestop() - cycleStart >= BUDGET_MS) then
            coroutine.yield()
            cycleStart, operations = debugprofilestop(), 0
        end
    end
    worker = coroutine.create(function() ns.BuildMap(mapID, Emit, Checkpoint, current.stateKey) end)
    ns.mapStatus = "Loading quest locations..."
    map.QuestLiteStatus:SetText(ns.mapStatus)
end

function ns.RequestMap(_, event)
    if event == "QUEST_DATA_LOAD_RESULT" and not ns.db.hidePvPQuests then return end
    if not map then return end
    if event == "PLAYER_REGEN_ENABLED" and combatDeferred and not InCombatLockdown() then
        combatDeferred = false
        Clear()
    end
    if event == "GOSSIP_SHOW" or event == "QUEST_GREETING" or event == "QUEST_DETAIL" then
        if not ns.ObserveQuestOffers(event) then return end
        contextRevision = contextRevision + 1
    elseif invalidatingEvents[event] then
        ns.ClearOfferObservations()
        contextRevision = contextRevision + 1
    end
    local key = StateKey()
    if ns.RequestMinimap then ns.RequestMinimap(key) end
    if InCombatLockdown() then DeferForCombat(); return end
    local mapID = map:GetMapID()
    if not map:IsShown() then pendingAt = nil; runner:Hide(); return end
    if not ns.db.map then Clear(); pendingAt = nil; runner:Hide(); return end
    if displayedMapID == mapID and displayedStateKey == key then return end
    if worker and job and job.mapID == mapID then
        if job.stateKey ~= key then refreshAfterScan = true end
        return
    end
    if displayedMapID ~= mapID then Clear() end
    local saved = cache[mapID]
    if saved and saved.stateKey == key then
        cacheClock = cacheClock + 1; saved.used = cacheClock
        Publish(saved, key)
        pendingAt = nil; runner:Hide()
        return
    end
    if pendingAt then return end
    refreshAfterScan = nil
    map.QuestLiteStatus:SetText("Loading quest locations...")
    pendingAt = GetTime() -- No artificial map-open delay.
    runner:Show()
end

runner:SetScript("OnUpdate", function()
    if InCombatLockdown() then DeferForCombat(); return end
    if not map or not map:IsShown() then Clear(); runner:Hide(); return end
    if pendingAt then
        if GetTime() < pendingAt then return end
        pendingAt = nil
        Start()
    end
    if not worker then return end
    local ok, reason = coroutine.resume(worker)
    if not ok then
        ns.mapStatus = "Map scan stopped: " .. tostring(reason)
        ns.Print(ns.mapStatus)
        Clear()
        map.QuestLiteStatus:SetText("Quest locations unavailable; see /ql status")
        runner:Hide()
    elseif coroutine.status(worker) == "dead" then
        Remember(job)
        Publish(job, job.stateKey)
        worker, job = nil, nil
        if refreshAfterScan then
            refreshAfterScan = nil
            pendingAt = GetTime()
        else
            runner:Hide()
        end
    end
end)

function ns.InitMap()
    if map then return end
    if not WorldMapFrame and C_AddOns and C_AddOns.LoadAddOn then
        C_AddOns.LoadAddOn("Blizzard_WorldMap")
    end
    map = WorldMapFrame
    if not (map and map.AddDataProvider and MapCanvasDataProviderMixin) then
        ns.mapStatus = "World map API unavailable on this client."
        ns.Print(ns.mapStatus)
        return
    end
    local status = map:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
    status:SetPoint("BOTTOM", map, "BOTTOM", 0, 24)
    map.QuestLiteStatus = status
    -- Join the shared button stack used by Questie/RareScanner when available.
    -- Otherwise anchor below the client's top-left map-pin control.
    local buttonLibrary = LibStub and LibStub("Krowi_WorldMapButtons-1.4", true)
    local optionsButton
    if buttonLibrary and buttonLibrary.IsForever and buttonLibrary.Add then
        optionsButton = buttonLibrary:Add(nil, "Button")
        optionsButton.Refresh = function() end
    else
        optionsButton = CreateFrame("Button", "QuestLiteWorldMapButton", map)
        local container = map.GetCanvasContainer and map:GetCanvasContainer() or map
        optionsButton:SetPoint("TOPLEFT", container, "TOPLEFT", 3, -36)
    end
    ns.StyleOptionsButton(optionsButton)
    optionsButton:SetFrameStrata("HIGH")
    optionsButton:SetFrameLevel(map:GetFrameLevel() + 20)
    optionsButton:SetScript("OnHide", function(self)
        if GameTooltip:GetOwner() == self then GameTooltip:Hide() end
    end)
    map.QuestLiteOptionsButton = optionsButton
    provider = CreateFromMixins(MapCanvasDataProviderMixin)
    function provider:RefreshAllData() ns.RequestMap(nil, "MAP_OPEN") end
    function provider:OnShow() ns.RequestMap(nil, "MAP_OPEN") end
    function provider:OnHide()
        pendingAt, refreshAfterScan = nil, nil
        Clear()
        runner:Hide()
    end
    function provider:RemoveAllData() Clear() end
    map:AddDataProvider(provider)
    local events = CreateFrame("Frame")
    for _, event in ipairs({"QUEST_LOG_UPDATE", "QUEST_TURNED_IN", "PLAYER_LEVEL_UP",
        "PLAYER_ENTERING_WORLD", "SKILL_LINES_CHANGED", "UPDATE_FACTION", "SPELLS_CHANGED", "QUEST_DATA_LOAD_RESULT",
        "BAG_UPDATE_DELAYED", "GOSSIP_SHOW", "QUEST_GREETING", "QUEST_DETAIL",
        "PLAYER_REGEN_DISABLED", "PLAYER_REGEN_ENABLED"}) do
        events:RegisterEvent(event)
    end
    events:SetScript("OnEvent", ns.RequestMap)
    ns.mapStatus = "Ready. Open a zone map to see quest locations."
    ns.RequestMap()
end
