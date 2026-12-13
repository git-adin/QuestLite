"""Offline Lua 5.1 regression tests; run with Python and lupa installed."""
from pathlib import Path
import sys
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.tools'))
from lupa.lua51 import LuaRuntime


class AddonTests(unittest.TestCase):
    def setUp(self):
        self.lua = LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute((ROOT / 'tests/wow_mock.lua').read_text())
        template = ET.parse(ROOT / 'QuestLite/Pins.xml').getroot()[0]
        self.lua.globals().pinTemplateMouseEnabled = template.attrib.get('enableMouse') == 'true'
        self.ns = self.lua.table(testing=True)
        for name in ['Core.lua', 'QuestVisibility.lua', 'Diagnostics.lua', 'AvailabilityPolicy.lua', 'AvailabilityPolicyData.lua', 'ForeverDBCorrections.lua', 'Database.lua', 'Options.lua', 'DropChances.lua', 'QuestItems.lua', 'Map.lua', 'Minimap.lua', 'MinimapButton.lua', 'SoftTargetCleanup.lua', 'LootSparkles.lua']:
            self.lua.execute((ROOT / 'QuestLite' / name).read_text(encoding='utf-8'), 'QuestLite', self.ns)
        self.lua.globals().ns = self.ns
        self.lua.execute("Fire('ADDON_LOADED','QuestLite'); Fire('PLAYER_LOGIN')")
        self.lua.execute("ns.db.showLowLevel=true")  # Existing cases isolate availability rules.

    def check(self, code):
        self.lua.execute(code)

    def test_quest_leftover_keeps_active_and_future_uses_then_updates_in_place(self):
        self.check("""
            items[500]={name='Quest tool',class=12}
            quests[1]={name='First step',sourceItemId=500}
            quests[2]={name='Later step',requiredSourceItems={500}}
            completed[1]=true
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE'); tip:AddLine('Quest tool')
            ns.testQuestItems.Tooltip(tip,{id=500}); Tick(140)
            assert(#tip.lines==2 and tip.lines[2]:find('Keep:',1,true))
            completed[2]=true; Fire('QUEST_TURNED_IN',2); Tick(140)
            assert(#tip.lines==2 and tip.lines[2]:find('safe to discard for known quests',1,true))
            active={2}; done[2]=true; Fire('QUEST_LOG_UPDATE'); Tick(140)
            assert(#tip.lines==2 and tip.lines[2]:find('active quest',1,true),'Ready quest allowed deletion before turn-in')
            ns.SetOption('questItemSafety',false)
            assert(tip.lines[2]=='','Disabling left stale advice visible')
            ns.testQuestItems.Tooltip(tip,{id=500}); Tick(5); assert(tip.lines[2]=='')
        """)

    def test_quest_leftovers_preserve_repeatables_unknowns_and_nonquest_utility(self):
        self.check("""
            items[500]={name='Turn-in token',class=12,relatedQuests={1}}
            quests[1]={name='Daily token',sourceItemId=500,specialFlags=1}; completed[1]=true
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE')
            ns.testQuestItems.Tooltip(tip,{id=500}); Tick(140)
            assert(tip.lines[1]:find('repeatable or daily',1,true))
            quests[1].specialFlags=0; quests[1].questFlags=4096
            ns.RefreshQuestItemSafety(); Tick(140)
            assert(tip.lines[1]:find('repeatable or daily',1,true))
            quests[1].questFlags=0; items[500].relatedQuests={1,99999}
            ns.RefreshQuestItemSafety(); Tick(140)
            assert(tip.lines[1]:find('could not be verified',1,true))
            items[500].relatedQuests={1}; items[500].class=15
            ns.RefreshQuestItemSafety(); Tick(140)
            assert(tip.lines[1]:find('may have other uses',1,true) and not tip.lines[1]:find('safe to discard',1,true))
            items[501]={name='Reward weapon',class=2,questRewards={1}}
            tip:SetOwner(UIParent,'ANCHOR_NONE'); tip.QuestLiteSafetyLine=nil
            tip:AddLine('Reward weapon'); ns.testQuestItems.Tooltip(tip,{id=501}); Tick(140)
            assert(#tip.lines==1,'Normal reward gear gained deletion advice')
        """)

    def test_quest_leftover_checks_starters_related_ids_and_character_scope(self):
        self.check("""
            items[500]={class=12,startQuest=1}
            quests[1]={name='Started by item'}
            quests[2]={name='Other faction',sourceItemId=500,requiredRaces=2}
            quests[81855]={name='Unsupported season',sourceItemId=500}
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE')
            ns.testQuestItems.Tooltip(tip,{id=500}); Tick(140)
            assert(tip.lines[1]:find('not finished',1,true))
            completed[1]=true; Fire('QUEST_TURNED_IN',1); Tick(140)
            assert(tip.lines[1]:find('safe to discard',1,true),'Other faction or SoD use blocked cleanup')
            C_QuestLog.IsQuestFlaggedCompleted=function() error('Unavailable completion data') end
            ns.RefreshQuestItemSafety(); Tick(140)
            assert(tip.lines[1]:find('could not be verified',1,true))
        """)

    def test_quest_item_analysis_is_bounded_and_does_not_write_wrong_hover(self):
        self.check("""
            for id=1,85 do
                items[500+id]={class=12}; quests[id]={sourceItemId=500+id}; completed[id]=true
            end
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE')
            ns.testQuestItems.Tooltip(tip,{id=501}); Tick(1)
            tip:SetOwner(UIParent,'ANCHOR_NONE'); tip.QuestLiteSafetyLine=nil
            items[999]={class=2}; tip:AddLine('Unrelated weapon')
            ns.testQuestItems.Tooltip(tip,{id=999}); Tick(140)
            assert(#tip.lines==1,'Late result attached to a different item')
            for id=1,85 do
                tip:SetOwner(UIParent,'ANCHOR_NONE'); tip.QuestLiteSafetyLine=nil
                ns.testQuestItems.Tooltip(tip,{id=500+id}); Tick(4)
            end
            assert(ns.testQuestItems.CacheSize()<=64)
            local secret=setmetatable({},{__index=function() error('Read secret item') end})
            issecretvalue=function(value) return value==secret end
            ns.testQuestItems.Tooltip(tip,secret)
        """)

    def test_quest_item_retention_follows_known_container_conversions(self):
        self.check("""
            items[500]={class=12}; items[501]={class=12,itemDrops={500}}
            quests[1]={name='Provided bundle',sourceItemId=500}; completed[1]=true
            quests[2]={name='Converted objective',objectives={[3]={{501}}}}
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE')
            ns.testQuestItems.Tooltip(tip,{id=500}); Tick(140)
            assert(tip.lines[1]:find('not finished',1,true),'Known conversion into a future quest item was ignored')
            completed[2]=true; Fire('QUEST_TURNED_IN',2); Tick(140)
            assert(tip.lines[1]:find('safe to discard',1,true))
        """)

    def test_quest_item_notes_use_native_tooltip_callbacks_and_clear_on_reuse(self):
        self.check("""
            GameTooltip=CreateFrame('GameTooltip'); ItemRefTooltip=CreateFrame('GameTooltip')
            callbacks={}; Enum={TooltipDataType={Item=1}}
            GameTooltip.HasScript=function() return true end
            ItemRefTooltip.HasScript=function() return true end
            TooltipDataProcessor={AddTooltipPostCall=function(kind,callback) callbacks[kind]=callback end}
        """)
        self.lua.execute((ROOT / 'QuestLite/QuestItems.lua').read_text(), 'QuestLite', self.ns)
        self.check("""
            ns.InitQuestItems()
            items[500]={class=12}; quests[1]={name='Finished source',sourceItemId=500}; completed[1]=true
            GameTooltip:SetOwner(UIParent,'ANCHOR_NONE'); GameTooltip:AddLine('Quest item')
            callbacks[1](GameTooltip,{id=500}); Tick(140)
            callbacks[1](GameTooltip,{id=500}); Tick(4)
            assert(#GameTooltip.lines==2 and GameTooltip.lines[2]:find('safe to discard',1,true))
            -- A native rebuild can reuse the font-string index without a clear event.
            GameTooltip:SetOwner(UIParent,'ANCHOR_NONE')
            GameTooltip:AddLine('Other weapon'); GameTooltip:AddLine('Soulbound')
            items[501]={class=2}; callbacks[1](GameTooltip,{id=501}); Tick(140)
            assert(#GameTooltip.lines==2 and GameTooltip.lines[2]=='Soulbound','Native binding line was overwritten')
            GameTooltip:GetScript('OnTooltipCleared')(GameTooltip)
            GameTooltip:SetOwner(UIParent,'ANCHOR_NONE'); GameTooltip:AddLine('Ordinary weapon')
            items[501]={class=2}
            callbacks[1](GameTooltip,{id=501}); Tick(140)
            assert(#GameTooltip.lines==1 and GameTooltip.QuestLiteSafetyLine==nil)
            local other=CreateFrame('GameTooltip'); other:SetOwner(UIParent,'ANCHOR_NONE')
            callbacks[1](other,{id=500}); Tick(140); assert(#other.lines==0)
        """)

    def test_betrayed_legacy_tail_hidden_but_forever_chain_and_real_turnins_preserved(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[151286]={name='Kaldorei Tome of Summoning',spawns={[12]={{22,30}}}}
            quests[3505]={name='Betrayed',nextQuestInChain=91497}
            quests[3506]={name='Betrayed',preQuestSingle={3505},nextQuestInChain=3507,startedBy={{151286}},finishedBy={{151286}}}
            quests[3507]={name='Betrayed',preQuestSingle={3506},startedBy={{151286}}}
            quests[91497]={name="Seals of the Sin'dorei",preQuestSingle={3505},nextQuestInChain=91500,startedBy={{151286}}}
            quests[91500]={name='An Explosive Gambit',preQuestSingle={91497},nextQuestInChain=91531,startedBy={{151286}}}
            quests[91531]={name='Revenge Exacted',preQuestSingle={91500},startedBy={{151286}}}
            quests[91538]={name="Sin'dorei Tome of Summoning",preQuestSingle={91497},startedBy={{151286}}}
            completed[3505]=true
            EnableMinimapMock(); miniPX,miniPY=.22,.3; ns.InitMinimap()
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local row=pin.quests[3506]
                    if row then world=true; assert(row.kind==(ready and 'turnin' or 'pickup')) end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[3506] then mini=true end end
                assert(world==wanted and mini==wanted,'Legacy Betrayed differs between maps')
            end
            Check(false)
            local steps=ns.GetNextChainSteps(3505)
            assert(#steps==1 and steps[1].id==91497,'Old reverse prerequisite leaked into next chain')
            steps=ns.GetNextChainSteps(91497)
            assert(#steps==2 and steps[1].id==91500 and steps[2].id==91538)
            ns.OpenQuestGuide(3506)
            assert(QuestLiteOptions.guideInfo.text:find('An Explosive Gambit',1,true))
            completed[91497]=true; active={91500,91538}; Fire('QUEST_LOG_UPDATE'); Tick(140); Check(false)
            UnitGUID=function() return 'Creature-0-1-0-0-151286-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=3506}} end}
            Fire('GOSSIP_SHOW'); Tick(140); Check(true)
            active={3506}; done[3506]=true; Fire('QUEST_LOG_UPDATE'); Tick(140); Check(true,true)
            assert(quests[3506].preQuestSingle[1]==3505 and quests[3505].nextQuestInChain==91497)
            local p={level=60,race=1,class=1,active={},skills={},skillsKnown=true}
            completed[3506]=true
            assert(not ns.test.Eligible(3507,p),'Old finale advertised after old turn-in')
            ns.db.filterAvailable=false; assert(ns.test.Eligible(3507,p),'Broad browsing lost legacy entry')
        """)

    def test_kurll_fishing_chain_requires_turnin_and_fishing_on_both_maps(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[10]={name='Kurll',spawns={[12]={{22,30}}}}
            quests[91488]={name='Home on the Range',startedBy={{10}},finishedBy={{10}}}
            quests[91610]={name='Winter Frontier Fishery',preQuestSingle={89001,91488},startedBy={{10}},finishedBy={{10}}}
            quests[91611]={name='Deadliest Catch',startedBy={{10}},finishedBy={{10}}}
            local rank=0
            C_SkillInfo={GetNumSkillLines=function() return 1 end,
                GetSkillLineInfo=function() return {skillID=356,rank=rank} end}
            EnableMinimapMock(); miniPX,miniPY=.22,.3; ns.InitMinimap()
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local row=pin.quests[91611]
                    if row then world=true; assert(row.kind==(ready and 'turnin' or 'pickup')) end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[91611] then mini=true end end
                assert(world==wanted and mini==wanted,'Kurll requirements differ between maps')
            end
            Fire('SKILL_LINES_CHANGED'); Tick(140); Check(false)
            rank=1; Fire('SKILL_LINES_CHANGED'); Tick(140); Check(false)
            completed[91488]=true; active={91610}; done[91610]=true
            Fire('QUEST_LOG_UPDATE'); Tick(140); Check(false)
            active={}; done={}; completed[91610]=true
            Fire('QUEST_TURNED_IN',91610); Tick(140); Check(true)
            rank=0; Fire('SKILL_LINES_CHANGED'); Tick(140); Check(false)
            ns.OpenQuestGuide(91611)
            assert(QuestLiteOptions.guideInfo.text:find('Fishing (skill 1)',1,true))
            active={91611}; done[91611]=true; Fire('QUEST_LOG_UPDATE'); Tick(140); Check(true,true)
            assert(not quests[91611].preQuestSingle and not quests[91611].requiredSkill,'Provider row mutated')
        """)

    def test_fishing_requirements_preserve_native_gates_intros_and_broad_browsing(self):
        self.check("""
            local p={level=60,race=1,class=1,active={},skills={},skillsKnown=true}
            quests[91488]={}; quests[91610]={}; quests[91611]={}; quests[89228]={}
            assert(ns.test.Eligible(91488,p),'Hide introduction incorrectly requires Fishing')
            completed[91610]=true
            assert(not ns.test.Eligible(91611,p))
            p.skillsKnown=false; assert(not ns.test.Eligible(91611,p),'Unknown collapsed profession list allowed pickup')
            p.skills[356]=1; assert(ns.test.Eligible(91611,p))
            assert(ns.test.Eligible(89228,p))
            quests[91611].requiredSkill={356,75}
            assert(not ns.test.Eligible(91611,p),'New native skill threshold ignored')
            p.skills[356]=75; assert(ns.test.Eligible(91611,p))
            quests[91611].preQuestSingle={999}
            assert(not ns.test.Eligible(91611,p),'Native prerequisite superseded by fallback')
            completed[999]=true; assert(ns.test.Eligible(91611,p))
            p.skills={}; ns.db.filterAvailable=false; assert(ns.test.Eligible(91611,p))
        """)

    def test_timbermaw_reputation_gates_and_refreshes_both_maps_at_neutral(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[10]={name='Elder Bramblesnap',spawns={[12]={{22,30}}}}
            local ids={86813,86812,86791,92065,92066}
            for _,id in ipairs(ids) do quests[id]={name='Timbermaw quest',startedBy={{10}},finishedBy={{10}}} end
            local standing=-1
            C_Reputation={GetFactionDataByID=function(id)
                assert(id==576); return {currentStanding=standing}
            end}
            EnableMinimapMock(); miniPX,miniPY=.22,.3; ns.InitMinimap()
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local row=pin.quests[86813]
                    if row then world=true; assert(row.kind==(ready and 'turnin' or 'pickup')) end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[86813] then mini=true end end
                assert(world==wanted and mini==wanted,'Timbermaw reputation refresh differs between maps')
            end
            Fire('UPDATE_FACTION'); Tick(140); Check(false)
            standing=0; Fire('UPDATE_FACTION'); Tick(140); Check(true)
            standing=-1; Fire('UPDATE_FACTION'); Tick(140); Check(false)
            ns.OpenQuestGuide(86813)
            assert(QuestLiteOptions.guideInfo.text:find('Neutral reputation with Timbermaw Hold',1,true))
            ns.db.filterAvailable=false; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(true)
            ns.db.filterAvailable=true; active={86813}; done[86813]=true
            Fire('QUEST_LOG_UPDATE'); Tick(140); Check(true,true)
            for _,id in ipairs(ids) do assert(quests[id].requiredMinRep==nil,'Provider row mutated') end
        """)

    def test_timbermaw_fallback_covers_documented_quests_preserves_intros_and_native_rep(self):
        self.check("""
            local p={active={},skills={},skillsKnown=true,level=60,race=1,class=1}
            local standing=-1
            C_Reputation={GetFactionDataByID=function(id) assert(id==576); return {currentStanding=standing} end}
            local count=0
            for id,rule in pairs(ns.questReputationRequirements) do
                if rule.minimum[1]==576 then
                count=count+1; quests[id]={}
                standing=-1; assert(not ns.test.Eligible(id,p))
                standing=0; assert(ns.test.Eligible(id,p),'Neutral threshold incorrect')
                standing=3000; assert(ns.test.Eligible(id,p))
                standing=nil; assert(not ns.test.Eligible(id,p))
                standing=0/0; assert(not ns.test.Eligible(id,p))
            end
            end
            assert(count==18)
            for _,id in ipairs({86746,86747}) do
                quests[id]={}; assert(ns.test.Eligible(id,p),'Reputation-building introduction hidden')
            end
            quests[86813].requiredMinRep={576,3000}
            standing=0; assert(not ns.test.Eligible(86813,p),'New native threshold ignored')
            standing=3000; assert(ns.test.Eligible(86813,p))
            C_Reputation=nil; GetFactionInfoByID=function(id) return 'Timbermaw',nil,4,0,3000,0 end
            assert(ns.test.Eligible(86812,p),'Legacy neutral reputation API failed')
        """)

    def test_state_secrets_requires_box_without_requiring_personal_rescue_chain(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[10]={name='Nazgrel',spawns={[12]={{32.3,35.8}}}}
            for _,id in ipairs({96376,96377,96379}) do
                quests[id]={name='State Secrets',questLevel=53,requiredLevel=48,
                    startedBy={{10}},finishedBy={{10}}}
            end
            local player={level=60,race=1,class=1,active={},skills={},skillsKnown=true}
            local owned=0
            GetItemCount=function(id,bank) assert(bank==false); return owned end
            EnableMinimapMock(); miniPX,miniPY=.323,.358
            ns.InitMinimap()
            local function Check(wanted,ready)
                ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local row=pin.quests[96376]
                    if row then world=true; assert(row.kind==(ready and 'turnin' or 'pickup')) end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[96376] then mini=true end end
                assert(world==wanted and mini==wanted,'Document Box gate differs between maps')
            end
            Check(false)
            for _,id in ipairs({96376,96377,96379}) do
                assert(not ns.test.Eligible(id,player))
                assert(not quests[id].requiredSourceItems and not quests[id].preQuestSingle)
            end
            ns.OpenQuestGuide(96376)
            assert(QuestLiteOptions.guideInfo.text:find('Document Box',1,true))
            owned=1; Fire('BAG_UPDATE_DELAYED'); Tick(140); Check(true)
            assert(not completed[96337],'Buying the box fabricated a completed prerequisite')
            for _,id in ipairs({96376,96377,96379}) do assert(ns.test.Eligible(id,player)) end
            owned=0; completed[96337]=true; Fire('BAG_UPDATE_DELAYED'); Tick(140); Check(false)
            owned=nil; Check(false)
            ns.db.filterAvailable=false; Check(true)
            ns.db.filterAvailable=true; active={96376}; done[96376]=true; Check(true,true)
            active={}; done={}; owned=1
            quests[96376].requiredSourceItems={999}
            GetItemCount=function(id) return id==999 and 0 or 1 end
            assert(not ns.test.Eligible(96376,player),'New native requirement did not supersede fallback')
        """)

    def test_oasis_requires_current_offer_and_uses_escort_stop_without_moving_tooga(self):
        self.check("""
            UnitLevel=function() return 60 end
            local oldSupport=LibQuestieDB.Support.Get
            LibQuestieDB.Support.Get=function(name)
                if name=='ZoneDB' then return {private={areaIdToUiMapId={[12]=1446}}} end
                return oldSupport(name)
            end
            ns.InitDatabase()
            npcs[5955]={name='Tooga',spawns={[12]={{29.5,60.5}}}}
            npcs[6015]={name='Torta',spawns={[12]={{66.5,25.5}}}}
            quests[1560]={name="Tooga's Quest",startedBy={{5955}},finishedBy={{6015}}}
            quests[97540]={name='Oasis',startedBy={{5955}},finishedBy={{5955}}}
            WorldMapFrame.mapID=1446
            EnableMinimapMock(); miniMapID=1446; miniPX,miniPY=.41,.54
            ns.InitMinimap(); ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local entry=pin.quests[97540]
                    if entry then
                        world=true
                        assert(entry.x==.41 and entry.y==.54,'Oasis used Tooga spawn coordinates')
                        assert(entry.kind==(ready and 'turnin' or 'pickup'))
                    end
                    if pin.quests[1560] then assert(pin.quests[1560].x==.295,'Escort starting position moved') end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[97540] then mini=true end end
                assert(world==wanted and mini==wanted,'Conditional Oasis marker differs between maps')
            end
            Check(false)
            active={1560}; Fire('QUEST_LOG_UPDATE'); Tick(140); Check(false)
            local steps=ns.GetNextChainSteps(1560)
            assert(#steps==1 and steps[1].id==97540 and steps[1].action=='During escort')
            ns.OpenQuestGuide(97540,'next')
            assert(QuestLiteOptions.guideInfo.text:find('wait for him to drink',1,true))
            assert(QuestLiteOptions.guideInfo.text:find('41.0, 54.0',1,true))
            UnitGUID=function() return 'Creature-0-1-0-0-5955-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=97540}} end}
            Fire('GOSSIP_SHOW'); Tick(140); Check(true)
            active={1560,97540}; done[97540]=true
            Fire('QUEST_LOG_UPDATE'); Tick(140); Check(true,true)
            assert(npcs[5955].spawns[12][1][1]==29.5 and not quests[97540].preQuestSingle)
        """)

    def test_repeatable_blue_icons_tooltips_and_reused_mixed_groups(self):
        self.check(r"""
            npcs[10]={name='Warsong Scout',spawns={[12]={{22,30}}}}
            quests[6547]={name='Warsong Scout Update',questLevel=21,specialFlags=1,
                startedBy={{10}},finishedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(blue,turnin)
                local world=WorldMapFrame.pins[1]
                local mini=select(2,next(ns.testMinimapActive))
                assert(world and mini)
                local expected=turnin and 'ActiveQuestIcon' or 'AvailableQuestIcon'
                for _,pin in ipairs({world,mini}) do
                    assert(pin.Icon.texture=='Interface\\GossipFrame\\'..expected, 'Wrong marker glyph')
                    assert(pin.Icon.desaturated==blue,'Wrong repeatable fallback colour')
                    assert(pin.Icon.vertexColor[1]==(blue and .2 or 1),'Stale pooled marker tint')
                end
                world:OnMouseEnter()
                assert(table.concat(QuestLiteTooltip.lines,' '):find('Repeatable | ',1,true))
                mini:GetScript('OnEnter')(mini)
                assert(table.concat(QuestLiteTooltip.lines,' '):find('Repeatable | ',1,true))
                return world,mini
            end
            local world,mini=Check(true,false)
            quests[2]={name='Regular quest',specialFlags=2,startedBy={{10}},finishedBy={{10}}}
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            local updatedWorld,updatedMini=Check(false,false)
            assert(updatedWorld==world and updatedMini==mini,'Mixed refresh replaced marker frames')
            active={6547}; done[6547]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(true,true) -- Regular pickup does not override the ready turn-in.
            active={6547,2}; done[2]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(false,true)
            active={2}; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(false,true) -- Regular turn-in wins over repeatable pickup.
            local texture=CreateFrame('Texture')
            C_Texture={GetAtlasInfo=function() return {} end}
            ns.SetMarkerIcon(texture,'pickup',{[1]={kind='pickup',repeatable=true}})
            assert(texture.atlas=='Recurringavailablequesticon' and not texture.desaturated)
            ns.SetMarkerIcon(texture,'turnin',{[1]={kind='turnin',repeatable=true}})
            assert(texture.atlas=='Recurringactivequesticon' and texture.vertexColor[1]==1)
            ns.SetMarkerIcon(texture,'pickup',{[2]={kind='pickup',repeatable=false}})
            assert(texture.atlas=='QuestNormal','Reused blue marker did not restore normal atlas')
            assert(ns.GetQuestSummary(6547).repeatable and not ns.GetQuestSummary(2).repeatable)
        """)

    def test_minimap_button_opens_options_saves_drag_and_hides_independently(self):
        self.check("""
            GameTooltip=CreateFrame("GameTooltip")
            EnableMinimapMock(); ns.InitMinimapButton()
            local button=ns.testMinimapButton
            assert(button and button:IsShown() and ns.db.minimapButtonAngle==225)
            local opened=0
            Settings.OpenToCategory=function() opened=opened+1 end
            button:GetScript('OnClick')(button)
            assert(QuestLiteOptions:IsShown() and QuestLiteOptions.tab=='filters')
            button:GetScript('OnEnter')(button)
            assert(GameTooltip:IsShown() and GameTooltip:GetOwner()==button)
            button:GetScript('OnLeave')(button)
            assert(not GameTooltip:IsShown())
            Minimap.GetEffectiveScale=function() return 2 end
            Minimap.GetCenter=function() return 100,100 end
            GetCursorPosition=function() return 200,400 end
            button:GetScript('OnDragStart')(button)
            button:GetScript('OnUpdate')(button)
            assert(math.abs(ns.db.minimapButtonAngle-90)<.001)
            button:GetScript('OnDragStop')(button)
            assert(not button:GetScript('OnUpdate'))
            settings.minimapButton:Change(false)
            assert(not button:IsShown() and ns.db.minimap)
            settings.minimapButton:Change(true)
            assert(button:IsShown() and ns.db.minimapButtonAngle==90)
            button:GetScript('OnDragStart')(button)
            GetCursorPosition=function() return 0/0,400 end
            button:GetScript('OnUpdate')(button)
            assert(ns.db.minimapButtonAngle==90)
            button:GetScript('OnHide')(button)
            assert(not button:GetScript('OnUpdate'))
            ns.db=nil; QuestLiteDB.minimapButtonAngle=0/0; ns.LoadSettings()
            assert(ns.db.minimapButtonAngle==225)
        """)

    def test_main_map_options_button_standalone_and_shared_stack(self):
        self.check("""
            GameTooltip=CreateFrame('GameTooltip')
            local button=WorldMapFrame.QuestLiteOptionsButton
            assert(button and button.point[1]=='TOPLEFT')
            local opened=0
            Settings.OpenToCategory=function() opened=opened+1 end
            button:GetScript('OnClick')(button)
            assert(QuestLiteOptions:IsShown() and QuestLiteOptions.tab=='filters')
            button:GetScript('OnEnter')(button)
            assert(GameTooltip:IsShown() and GameTooltip:GetOwner()==button)
            assert(#GameTooltip.lines==2,'World map tooltip advertised minimap dragging')
            button:GetScript('OnHide')(button)
            assert(not GameTooltip:IsShown())
            local count=#frames; ns.InitMap(); assert(#frames==count)
            settings.map:Change(false); settings.minimapButton:Change(false)
            assert(WorldMapFrame.QuestLiteOptionsButton==button)
            button:GetScript('OnClick')(button); assert(QuestLiteOptions:IsShown() and QuestLiteOptions.tab=='filters')
            sharedLibrary={IsForever=true,Add=function(self,template,kind)
                assert(template==nil and kind=='Button')
                self.added=(self.added or 0)+1
                self.button=CreateFrame(kind,nil,WorldMapFrame)
                return self.button
            end}
            LibStub=function(name,silent)
                assert(name=='Krowi_WorldMapButtons-1.4' and silent)
                return sharedLibrary
            end
        """)
        self.lua.execute((ROOT / 'QuestLite/Map.lua').read_text(encoding='utf-8'), 'QuestLite', self.ns)
        self.check("""
            ns.InitMap()
            assert(sharedLibrary.added==1 and WorldMapFrame.QuestLiteOptionsButton==sharedLibrary.button)
            assert(type(sharedLibrary.button.Refresh)=='function')
            sharedLibrary.button:Refresh()
        """)

    def test_custom_options_tabs_apply_settings_and_reuse_the_window(self):
        self.check("""
            SlashCmdList.QUESTLITE('')
            local panel=QuestLiteOptions
            assert(panel:IsShown() and panel.tab=='filters' and panel.pages.filters:IsShown())
            assert(not panel.pages.map:IsShown() and not panel.pages.guide:IsShown())
            panel.checks.hidePvPQuests:SetChecked(true)
            panel.checks.hidePvPQuests:GetScript('OnClick')(panel.checks.hidePvPQuests)
            assert(ns.db.hidePvPQuests and panel.checks.hidePvPQuests:GetChecked())
            panel.plus:GetScript('OnClick')(panel.plus); assert(ns.db.levelsBelow==6)
            ns.SetOption('levelsBelow',500); assert(ns.db.levelsBelow==80)
            ns.SetOption('levelsBelow',-1); assert(ns.db.levelsBelow==0)
            ns.SetOption('levelsBelow',0/0); assert(ns.db.levelsBelow==0)
            ns.SetOption('hiddenQuests',true); assert(type(ns.db.hiddenQuests)=='table')
            panel.tabs.map:GetScript('OnClick')(panel.tabs.map)
            assert(panel.pages.map:IsShown() and not panel.pages.filters:IsShown())
            ns.SetOption('enabled',false)
            assert(not ns.db.enabled and cvars.outlineModeShowLootEffectWhenDisabled=='0')
            assert(ns.db.map and ns.db.minimap,'Sparkle option disabled unrelated features')
            local count=#frames
            panel:Hide(); SlashCmdList.QUESTLITE('')
            assert(#frames==count and QuestLiteOptions==panel,'Options leaked frames')
            assert(panel.checks.hidePvPQuests.hitRectInsets[2]<0,'Checkbox label is not clickable')
        """)

    def test_clickable_marker_guide_partial_search_and_step_drilldown(self):
        self.check("""
            npcs[10]={name='Quest giver',spawns={[12]={{22,30}}}}
            quests[1]={name='Rock collection',preQuestSingle={2},startedBy={{10}}}
            quests[2]={name='Meet the ogres',startedBy={{10}}}
            ns.db.filterAvailable=false; ns.RequestMap(); Tick(120)
            local pin=WorldMapFrame.pins[1]
            pin:GetScript('OnMouseUp')(pin,'LeftButton')
            assert(QuestLiteQuestPicker.viewing and #QuestLiteQuestPicker.ids==2)
            for _,button in ipairs(QuestLiteQuestPicker.rows) do
                if button.questID==1 then button:GetScript('OnClick')(button); break end
            end
            local panel=QuestLiteOptions
            assert(panel.tab=='guide' and panel.selected==1 and not next(ns.db.hiddenQuests))
            assert(panel.rows[1].button.questID==2 and panel.rows[1].detail.text:find('Quest giver',1,true))
            panel.rows[1].button:GetScript('OnClick')(panel.rows[1].button)
            assert(panel.selected==2 and panel.guideInfo.text:find('No missing quest',1,true))
            panel.search:SetText('collection'); panel.search:GetScript('OnEnterPressed')(panel.search)
            assert(panel.selected==1,'Partial-name lookup failed')
            completed[2]=true; Fire('QUEST_TURNED_IN',2)
            assert(not panel.rows[1].button:IsShown(),'Visible guide did not refresh after turn-in')
            panel.search:SetText('|Hquest:1:10|h[Rock collection]|h')
            panel.search:GetScript('OnEnterPressed')(panel.search)
            assert(panel.selected==1,'Pasted quest link lookup failed')
            panel.search:SetText('no such quest'); panel.search:GetScript('OnEnterPressed')(panel.search)
            assert(not panel.selected and panel.guideInfo.text:find('No matching',1,true))
            EnableMinimapMock(); ns.InitMinimap(); Tick(120)
            local mini=select(2,next(ns.testMinimapActive))
            mini.data={quests={[1]={kind='pickup'}}}
            mini:GetScript('OnMouseUp')(mini,'LeftButton')
            assert(panel.selected==1,'Minimap click did not open guide')
        """)

    def test_guide_search_and_route_pages_are_bounded_and_alternatives_stay_choices(self):
        self.check("""
            for id=1,30 do quests[id]={name='Many matches '..id} end
            ns.OpenOptions('guide'); local panel=QuestLiteOptions
            panel.search:SetText('many matches'); panel.search:GetScript('OnEnterPressed')(panel.search)
            assert(#panel.results==20 and panel.more and #panel.rows==4)
            assert(panel.next:IsShown()); panel.next:GetScript('OnClick')(panel.next)
            assert(panel.page==2)
            local count=#frames
            for i=1,5 do ns.OpenOptions('guide') end
            assert(#frames==count,'Search allocated more UI rows')
            quests[100]={name='Choose a path',preQuestSingle={101,102}}
            quests[101]={name='First path',preQuestSingle={103}}
            quests[102]={name='Second path',preQuestSingle={104}}
            quests[103]={name='Earlier first'}; quests[104]={name='Earlier second'}
            ns.OpenQuestGuide(100)
            local hints,steps=ns.GetPrerequisiteHints(100)
            assert(#steps==2 and steps[1].alternative and steps[2].alternative,
                'Mutually alternative branches expanded as cumulative steps')
            local chosen=panel.rows[1].button.questID
            panel.rows[1].button:GetScript('OnClick')(panel.rows[1].button)
            assert(panel.selected==chosen and panel.rows[1].button:IsShown())
            local before=panel.selected
            panel.back:GetScript('OnClick')(panel.back)
            assert(panel.selected==nil and #panel.results==20)
        """)

    def test_betrayed_requires_current_offer_without_inventing_a_level_or_chain(self):
        self.check("""
            UnitLevel=function() return 45 end
            UnitRace=function() return 'Orc','Orc',2 end
            UnitFactionGroup=function() return 'Horde' end
            npcs[4485]={name='Belgrom Rockmaul',spawns={[12]={{22,30}}}}
            quests[3504]={name='Betrayed',requiredLevel=44,questLevel=53,requiredRaces=2,
                startedBy={{4485}},finishedBy={{4485}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local function Check(wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[3504] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[3504] then mini=true end end
                assert(world==wanted and mini==wanted,'Betrayed availability differs between maps')
            end
            Check(false)
            settings.filterAvailable:Change(false); Tick(120); Check(true)
            settings.filterAvailable:Change(true); Tick(120); Check(false)
            UnitGUID=function() return 'Creature-0-1-0-0-4485-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=3504}} end}
            Fire('GOSSIP_SHOW'); Tick(120); Check(true)
            local player={active={},skills={},level=45,race=1,class=1,confirmed={[3504]=true}}
            assert(not ns.test.Eligible(3504,player),'Offer bypassed Horde restriction')
            C_GossipInfo.GetAvailableQuests=function() return {} end
            Fire('GOSSIP_SHOW'); Tick(120); Check(false)
            active={3504}; done[3504]=true; Fire('QUEST_LOG_UPDATE'); Tick(120); Check(true)
            assert(quests[3504].requiredLevel==44 and quests[3504].questLevel==53)
            assert(not quests[3504].preQuestSingle and not quests[3504].preQuestGroup)
        """)

    def test_quest_guide_and_details_distinguish_pickup_level_from_difficulty(self):
        self.check("""
            quests[3504]={name='Betrayed',requiredLevel=44,questLevel=53}
            local description=ns.GetQuestLevelDescription(3504)
            assert(description=='Quest level 53 | Minimum pickup level: 44')
            ns.OpenQuestGuide(3504)
            local info=QuestLiteOptions.guideInfo.text
            assert(info:find(description,1,true) and info:find('Availability is unverified',1,true))
            for _,bodyOnly in ipairs({true,false}) do
                local tooltip=CreateFrame('GameTooltip')
                tooltip:SetOwner(UIParent,'ANCHOR_NONE')
                ns.ShowQuestDetails(tooltip,3504,bodyOnly)
                local text=table.concat(tooltip.lines,' ')
                assert(text:find(description,1,true) and text:find('current NPC offer',1,true))
            end
            quests[900001]={name='Unknown minimum',questLevel=53,requiredLevel=0}
            assert(ns.GetQuestLevelDescription(900001):find('Minimum pickup level: unknown',1,true))
        """)

    def test_zone_wide_starters_use_destinations_on_both_maps_and_keep_item_requirement(self):
        self.check("""
            npcs[10]={name='Source creature',spawns={[12]={{70,70}}}}
            npcs[11]={name='Homing robot',spawns={[12]={{22,30}}}}
            objects[12]={name='Crystal',spawns={[12]={{23,30}}}}
            items[20]={name='Beacon',npcDrops={10}}
            for _,id in ipairs({351,485,635,2766}) do
                quests[id]={name='Zone drop '..id,questLevel=10,startedBy={{},{},{20}},
                    finishedBy=id==635 and {{},{12}} or {{11}}}
            end
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local function Check(wanted,ready)
                for _,id in ipairs({351,485,635,2766}) do
                    local world,mini=false,false
                    for _,pin in ipairs(WorldMapFrame.pins) do
                        local entry=pin.quests[id]
                        if entry then
                            world=true
                            assert(entry.x<.3 and entry.label~='Source creature')
                            assert(entry.kind==(ready and 'turnin' or 'pickup'))
                            assert(ready and entry.dropStarter==nil or not ready and entry.dropStarter=='destination')
                            pin:OnMouseEnter()
                            local text=table.concat(QuestLiteTooltip.lines,' ')
                            if not ready then
                                assert(text:find('Item quest destination',1,true))
                                assert(text:find('obtain the zone-wide quest-starting drop first',1,true))
                                assert(not text:find('Possible source area',1,true))
                            end
                        end
                    end
                    for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                    assert(world==wanted and mini==wanted,'Zone-drop destination differs between maps')
                end
            end
            Check(true)
            -- The robot not offering the quest must not hide a reference destination.
            UnitGUID=function() return 'Creature-0-1-0-0-11-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {} end}
            Fire('GOSSIP_SHOW'); Tick(120); Check(true)
            settings.itemDropLocations:Change(false); Tick(120); Check(false)
            settings.itemDropLocations:Change(true); Tick(120); Check(true)
            for _,id in ipairs({351,485,635,2766}) do ns.SetQuestHidden(id,true) end
            Tick(120); Check(false)
            for _,id in ipairs({351,485,635,2766}) do ns.SetQuestHidden(id,false) end
            Tick(120); Check(true)
            active={351,485,635,2766}; Fire('QUEST_LOG_UPDATE'); Tick(120); Check(false)
            for _,id in ipairs(active) do done[id]=true end
            settings.itemDropLocations:Change(false); Tick(120); Check(true,true)
        """)

    def test_zone_drop_destination_does_not_follow_player_or_reselect_sources_on_refresh(self):
        self.check("""
            npcs[10]={name='Source',spawns={[12]={{20,30},{35,30},{70,30}}}}
            npcs[11]={name='Homing robot',spawns={[12]={{22,30}}}}
            items[20]={name='Beacon',npcDrops={10}}
            quests[2766]={name='Find OOX-22/FE!',startedBy={{},{},{20}},finishedBy={{11}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local function Check(visible)
                local seen=false
                for _,pin in pairs(ns.testMinimapActive) do
                    local entry=pin.data.quests[2766]
                    if entry then
                        seen=true
                        assert(entry.x==.22 and entry.y==.3 and entry.dropStarter=='destination')
                        assert(entry.label=='Homing robot')
                    end
                end
                assert(seen==visible,'Destination visibility did not follow its actual range')
                for _,pin in ipairs(WorldMapFrame.pins) do
                    if pin.quests[2766] then assert(pin.quests[2766].x==.22) end
                end
            end
            Check(true)
            miniPX=.21; Tick(10); Check(true)
            miniPX=.35; Tick(10); Check(false)
            miniPX=.70; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(120); Check(false)
            miniPX=.20; Tick(10); Check(true)
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(120); Check(true)
        """)

    def test_zone_drop_missing_finisher_falls_back_and_ordinary_drops_keep_sources(self):
        self.check("""
            npcs[10]={name='Source',spawns={[12]={{22,30}}}}
            items[20]={name='Starter',npcDrops={10}}
            quests[2766]={name='Missing destination',startedBy={{},{},{20}}}
            quests[900001]={name='Ordinary item quest',startedBy={{},{},{20}},finishedBy={{10}}}
            ns.RequestMap(); Tick(120)
            for _,id in ipairs({2766,900001}) do
                local entry=WorldMapFrame.pins[1].quests[id]
                assert(entry and entry.dropStarter==true and entry.label=='Starter')
            end
        """)

    def test_skipped_breadcrumb_warning_has_location_and_respects_character_and_alternatives(self):
        self.check("""
            npcs[10]={name='Referral giver',spawns={[12]={{22,30}}}}
            quests[100]={name='Destination',breadcrumbs={1,1,2,3,4,5,6,7,8,9}}
            for id=1,9 do quests[id]={name='Referral '..id,startedBy={{10}}} end
            quests[2].requiredRaces=2; quests[3].requiredClasses=8
            completed[4]=true; active={5,100}
            quests[6].exclusiveTo={99}; completed[99]=true
            quests[7].availableUntilCompleted=98; completed[98]=true
            quests[8].exclusiveTo={5}; quests[9].requiredRaces=2
            local before=#messages
            Fire('QUEST_ACCEPTED',2,100)
            assert(#messages==before+1)
            local text=messages[#messages]
            assert(text:find('Destination',1,true) and text:find('Referral 1',1,true))
            assert(text:find('Referral giver',1,true) and text:find('22.0, 30.0',1,true))
            Fire('QUEST_ACCEPTED',2,100); assert(#messages==before+1,'Duplicate acceptance spammed')
            assert(active[2]==100 and #active==2,'Warning changed quest log')
            ns.OpenOptions('filters')
            assert(QuestLiteOptions.checks.breadcrumbWarnings:GetChecked()==true)
            ns.SetOption('breadcrumbWarnings',false)
            quests[101]={name='Other destination',breadcrumbs={1}}
            Fire('QUEST_ACCEPTED',1,101); assert(#messages==before+1,'Disabled warning printed')
            ns.SetOption('breadcrumbWarnings',true)
            Fire('QUEST_ACCEPTED',1,101); assert(#messages==before+2)
        """)

    def test_breadcrumb_warning_bounds_unknown_data_and_missing_event_id(self):
        self.check("""
            quests[100]={name='Many referrals',breadcrumbs={}}
            for id=1,8 do quests[id]={name='Referral '..id}; quests[100].breadcrumbs[id]=id end
            active={100}
            local before=#messages
            Fire('QUEST_ACCEPTED',1)
            assert(#messages==before+6,'Expected five references plus omission notice')
            assert(messages[before+1]:find('pickup location unknown',1,true))
            Fire('QUEST_ACCEPTED',nil,nil); Fire('QUEST_ACCEPTED',1,0/0)
            assert(#messages==before+6)
            quests[101]={name='No breadcrumb data',preQuestSingle={1}}
            Fire('QUEST_ACCEPTED',2,101); assert(#messages==before+6,'Ordinary prerequisite warned as breadcrumb')
            local rows=ns.GetSkippedBreadcrumbs(91737)
            assert(#rows==0,'Invented Remote Contact breadcrumb')
            for id=200,264 do
                quests[id]={name='Destination '..id,breadcrumbs={1}}
                Fire('QUEST_ACCEPTED',1,id)
            end
            before=#messages; Fire('QUEST_ACCEPTED',1,200)
            assert(#messages==before+1,'Bounded session suppression never evicted old entries')
        """)

    def test_details_deduplicates_objectives_and_trusts_active_character_eligibility(self):
        self.check("""
            quests[100]={name='Active restricted quest',requiredRaces=2,requiredClasses=8,objectivesText={'Go to the keeper.'}}
            active={100}
            GetQuestLogQuestText=function() return 'Story text.','Go to the keeper.' end
            C_QuestLog.GetQuestObjectives=function() return {{text='Go to the keeper.'},{text='  Go to the keeper.  '},{text='0/1 Token'}} end
            local text=ns.GetQuestDetailsText(100)
            local _,count=text:gsub('Go to the keeper%.','')
            assert(count==1,'Quest log summary and progress duplicated')
            assert(text:find('0/1 Token',1,true),'Distinct objective progress lost')
            assert(text:find('already accepted in your quest log',1,true))
            assert(not text:find('does not match this character',1,true),'Accepted quest falsely labeled ineligible')
            ns.OpenQuestGuide(100,'details')
            assert(QuestLiteOptions.detailsScroll:IsShown())
            for _,row in ipairs(QuestLiteOptions.rows) do assert(not row.button:IsShown() and not row.detail:IsShown()) end
            active={}; completed[100]=true
            assert(ns.GetQuestDetailsText(100):find('quest already completed',1,true))
            completed[100]=nil
            assert(ns.GetQuestDetailsText(100):find('does not match this character',1,true),'Unaccepted restriction was erased')
        """)

    def test_veteran_branches_are_exclusive_and_guide_keeps_only_chosen_route(self):
        self.check("""
            quests[96550]={name='Battle Recall'}
            quests[92101]={name='Lifted by Legacy',preQuestSingle={96550}}
            quests[93510]={name='Wake Memories',preQuestSingle={96550}}
            completed[96550]=true
            local p={level=60,race=1,class=1,active={},skills={},skillsKnown=true}
            assert(not ns.test.Eligible(93510,p),'Unconfirmed branch pickup advertised')
            p.confirmed={[93510]=true}; assert(ns.test.Eligible(93510,p)); p.confirmed=nil
            active={92101}; p.active={[92101]=true}
            assert(not ns.test.Eligible(93510,p),'Wake Memories shown while Lifted by Legacy active')
            local steps=ns.GetNextChainSteps(96550)
            assert(#steps==1 and steps[1].id==92101 and steps[1].action=='In quest log')
            active={}; completed[92101]=true; p.active={}
            assert(not ns.test.Eligible(93510,p))
            steps=ns.GetNextChainSteps(96550); assert(#steps==1 and steps[1].id==92101)
            completed[92101]=nil
            steps=ns.GetNextChainSteps(96550)
            assert(#steps==2 and steps[1].action=='Alternative follow-up' and steps[2].action=='Alternative follow-up')
            active={93510}; completed[93510]=nil; p.active={[93510]=true}
            assert(not ns.test.Eligible(92101,p))
            assert(ns.GetQuestSummary(93510).availabilityNote:find('Embroidered Scabbard',1,true))
            assert(not quests[93510].exclusiveTo and not quests[92101].exclusiveTo,'Provider exclusivity changed')
        """)

    def test_barkskin_exact_neutral_gate_live_reputation_and_unknown_unlocks(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[256650]={name='Elder Pinespeaker',spawns={[12]={{22,30}}}}
            for _,id in ipairs({93833,95108,96666}) do
                quests[id]={name='Pinespeaker quest',startedBy={{256650}},finishedBy={{256650}}}
            end
            local standing=-1
            C_Reputation={GetFactionDataByID=function() return {name='Barkskin Burrow',currentStanding=standing} end}
            local p={level=60,race=1,class=1,active={},skills={},skillsKnown=true}
            assert(not ns.test.Eligible(93833,p),'Wicked Wisdom offered before Neutral')
            local text,meets=ns.GetQuestReputationText(93833)
            assert(not meets and text:find('requires Neutral; current Unfriendly (2999/3000)',1,true))
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[93833] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[93833] then mini=true end end
                assert(world==wanted and mini==wanted,'Exact rep gate differs between maps')
            end
            Fire('UPDATE_FACTION'); Tick(140); Check(false)
            ns.OpenQuestGuide(93833,'details')
            assert(QuestLiteOptions.detailsText:GetText():find('current Unfriendly',1,true))
            standing=0; Fire('UPDATE_FACTION'); Tick(140); Check(true)
            assert(QuestLiteOptions.detailsText:GetText():find('current Neutral (0/3000)',1,true),'Open details did not refresh on reputation gain')
            for _,id in ipairs({95108,96666}) do
                assert(not ns.test.Eligible(id,p),'Unknown exact unlock advertised from minimum floor')
                p.confirmed={[id]=true}; assert(ns.test.Eligible(id,p)); p.confirmed=nil
            end
            quests[93833].requiredMinRep={2747,3000}
            assert(not ns.test.Eligible(93833,p),'Stronger native requirement ignored')
            assert(ns.GetQuestReputationText(93833):find('requires Friendly',1,true))
            C_Reputation=nil
            GetFactionInfoByID=function() return 'Barkskin Burrow','',5,3000,9000,3001 end
            assert(ns.GetQuestReputationText(93833):find('current Friendly (1/6000)',1,true))
            GetFactionInfoByID=nil
            text,meets=ns.GetQuestReputationText(93833)
            assert(not meets and text:find('current unknown',1,true))
        """)

    def test_meet_elders_turnin_unlocks_three_followups_on_both_maps(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[10]={name='Burrow giver',spawns={[12]={{22,30}}}}
            quests[91697]={name='Meet the Elders',startedBy={{10}},finishedBy={{10}}}
            local ids={93825,93826,93827}
            for _,id in ipairs(ids) do quests[id]={name='Follow-up',startedBy={{10}}} end
            C_Reputation={GetFactionDataByID=function() return {currentStanding=-1000} end}
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted)
                for _,id in ipairs(ids) do
                    local world,mini=false,false
                    for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                    for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                    assert(world==wanted and mini==wanted,'Meet Elders prerequisite differs between maps')
                end
            end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(false)
            active={91697}; done[91697]=true; Fire('QUEST_LOG_UPDATE'); Tick(140); Check(false)
            completed[91697]=true; active={}; done={}
            Fire('QUEST_TURNED_IN',91697); Tick(140); Check(true)
            quests[93825].preQuestSingle={999}
            local p={level=60,race=1,class=1,active={},skills={},skillsKnown=true}
            assert(not ns.test.Eligible(93825,p),'Native prerequisites did not win')
            assert(not quests[93826].preQuestSingle,'Provider prerequisites mutated')
        """)

    def test_veteran_referral_requires_actual_offer_not_just_same_named_npc(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[255009]={name='Veteran of the Third War',spawns={[12]={{22,30}}}}
            npcs[255038]={name='Veteran of the Third War',spawns={[12]={{22,30}}}}
            objects[654121]={name='Embroidered Scabbard',spawns={[12]={{22,30}}}}
            quests[92100]={name='Anywhere But Here',startedBy={{255009}},finishedBy={{},{654121}}}
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local row=pin.quests[92100]
                    if row then world=true; assert(row.kind==(ready and 'turnin' or 'pickup')) end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[92100] then mini=true end end
                assert(world==wanted and mini==wanted,'Veteran conditional pickup differs between maps')
            end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(false)
            local npc=255038
            UnitGUID=function() return 'Creature-0-1-0-0-'..npc..'-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {} end}
            Fire('GOSSIP_SHOW'); Tick(140); Check(false)
            npc=255009; Fire('GOSSIP_SHOW'); Tick(140); Check(false)
            C_GossipInfo.GetAvailableQuests=function() return {{questID=92100}} end
            Fire('GOSSIP_SHOW'); Tick(140); Check(true)
            C_GossipInfo.GetAvailableQuests=function() return {} end
            Fire('GOSSIP_SHOW'); Tick(140); Check(false)
            ns.db.filterAvailable=false; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(true)
            ns.db.filterAvailable=true; active={92100}; done[92100]=true
            Fire('QUEST_LOG_UPDATE'); Tick(140); Check(true,true)
            assert(ns.GetQuestSummary(92100).availabilityNote:find('actual quest offer',1,true))
            assert(quests[92100].startedBy[1][1]==255009 and not quests[92100].preQuestSingle)
        """)

    def test_hyjal_tiala_and_marn_conditional_pickups_need_their_own_offers(self):
        self.check("""
            UnitLevel=function() return 60 end
            local ids={99670,96301}
            local giver=40833
            npcs[40833]={name='Tiala Whitemane',spawns={[12]={{22,30}}}}
            npcs[264795]={name='Marn Euhorn',spawns={[12]={{22,30}}}}
            quests[99670]={name='Return to Jereman',startedBy={{40833}},finishedBy={{40833}}}
            quests[96301]={name='Power Wash',startedBy={{264795}},finishedBy={{264795}},sourceItemId=500}
            quests[92017]={name='Cleansing Winds',startedBy={{264795}},finishedBy={{264795}}}
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(first,second,keepOffer,turnin)
                ns.RequestMap(nil,keepOffer and 'MAP_OPEN' or 'FORCE_REFRESH'); Tick(140)
                for i,id in ipairs(ids) do
                    local wanted=i==1 and first or i==2 and second
                    local world,mini=false,false
                    for _,pin in ipairs(WorldMapFrame.pins) do
                        if pin.quests[id] then world=true; if turnin then assert(pin.quests[id].kind=='turnin') end end
                    end
                    for _,pin in pairs(ns.testMinimapActive) do
                        if pin.data.quests[id] then mini=true; if turnin then assert(pin.data.quests[id].kind=='turnin') end end
                    end
                    assert(world==wanted and mini==wanted,'Conditional Hyjal pickup leaked: '..id)
                end
            end
            Check(false,false)
            -- Related stories are guidance, not invented hard prerequisites.
            for _,id in ipairs({96930,96931,92169,92833,93444}) do completed[id]=true end
            Check(false,false)
            local offered={{questID=99670}}
            UnitGUID=function() return 'Creature-0-1-0-0-'..giver..'-000001' end
            C_GossipInfo={GetAvailableQuests=function() return offered end}
            Fire('GOSSIP_SHOW'); Tick(140); Check(true,false,true)
            offered={}; Fire('GOSSIP_SHOW'); Tick(140); Check(false,false,true)
            giver=264795; offered={{questID=96301},{questID=92017}}
            Fire('GOSSIP_SHOW'); Tick(140); Check(false,true,true)
            assert(ns.GetQuestSummary(99670).availabilityNote:find('Capricious Corvid',1,true))
            assert(ns.GetQuestSummary(96301).availabilityNote:find('Bait the Beast',1,true))
            offered={}; Fire('GOSSIP_SHOW'); Tick(140); Check(false,false,true)
            ns.db.filterAvailable=false; Check(true,true)
            ns.db.filterAvailable=true; active={99670,96301}; done[99670]=true; done[96301]=true
            Check(true,true,false,true)
            assert(quests[96301].requiredSourceItems==nil,'Provided heart became an inventory pickup gate')
            -- New native prerequisites still take priority over observed offers.
            active={}; done={}; quests[96301].preQuestSingle={1234}
            offered={{questID=96301}}; Fire('GOSSIP_SHOW'); Tick(140); Check(false,false,true)
            completed[1234]=true
            Fire('GOSSIP_SHOW'); Tick(140); Check(false,true,true)
        """)

    def test_all_barkskin_interior_pickups_include_fennar_and_preserve_outside_quests(self):
        self.check("""
            UnitLevel=function() return 60 end
            local p={level=60,race=1,class=1,active={},skills={},skillsKnown=true}
            local standing=-3001
            C_Reputation={GetFactionDataByID=function(id) assert(id==2747); return {currentStanding=standing} end}
            local count=0
            for id,rule in pairs(ns.questReputationRequirements) do
                if rule.minimum[1]==2747 then
                    count=count+1; quests[id]={}
                    local prerequisite=ns.chainPrerequisiteOverrides[id]
                    for _,other in ipairs(prerequisite or {}) do completed[other]=true end
                    assert(not ns.test.Eligible(id,p),'Hostile interior pickup leaked: '..id)
                    standing=rule.minimum[2]; assert(ns.test.Eligible(id,p)==not ns.pickupPolicy.offerOnly[id]); standing=-3001
                    for _,other in ipairs(prerequisite or {}) do completed[other]=nil end
                end
            end
            assert(count==15)
            for _,id in ipairs({93952,93925}) do
                quests[id]={}; assert(ns.test.Eligible(id,p),'Outside reputation-building quest hidden')
            end
            npcs[256626]={name='Fennar Mossmane',spawns={[12]={{22,30}}}}
            local ids={93828,93830,95273}
            for _,id in ipairs(ids) do quests[id]={name='Fennar quest',startedBy={{256626}},finishedBy={{256626}}} end
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted,keepOffer)
                ns.RequestMap(nil,keepOffer and 'MAP_OPEN' or 'UPDATE_FACTION'); Tick(140)
                for _,id in ipairs(ids) do
                    local world,mini=false,false
                    for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                    for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                    assert(world==wanted and mini==wanted,'Fennar reputation filter differs between maps')
                end
            end
            Check(false)
            -- Neither the interaction floor nor guessed later ranks prove availability.
            for _,rank in ipairs({-3000,-735,0,3000,42000}) do standing=rank; Check(false) end
            standing=-735
            for _,id in ipairs(ids) do
                assert(ns.GetQuestSummary(id).availabilityNote:find('current NPC offer',1,true))
            end
            UnitGUID=function() return 'Creature-0-1-0-0-256626-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=93828},{questID=93830},{questID=95273}} end}
            Fire('GOSSIP_SHOW'); Tick(140); Check(true,true)
            C_GossipInfo.GetAvailableQuests=function() return {} end
            Fire('GOSSIP_SHOW'); Tick(140); Check(false,true)
            standing=-3001; Check(false)
            ns.db.filterAvailable=false; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
            local found=false
            for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[93828] then found=true end end
            assert(found,'Broad browsing lost cave quest')
            ns.db.filterAvailable=true; active={93828}; done[93828]=true
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
            found=false
            for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[93828] then found=pin.quests[93828].kind=='turnin' end end
            assert(found,'Ready Fennar turn-in suppressed')
        """)

    def test_threading_solution_waits_for_both_horde_zetgan_turnins(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[265788]={name="Kal'tinzan",spawns={[12]={{22,30}}}}
            npcs[244511]={name="Zet'gan",spawns={[12]={{30,40}}}}
            quests[95769]={name='Threading a Solution',startedBy={{265788}},finishedBy={{265788}}}
            quests[95026]={name='Blight No More',startedBy={{244511}},finishedBy={{244511}}}
            quests[92592]={name='Final Death',startedBy={{244511}},finishedBy={{244511}}}
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted,keepOffer)
                ns.RequestMap(nil,keepOffer and 'MAP_OPEN' or 'FORCE_REFRESH'); Tick(140)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[95769] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[95769] then mini=true end end
                assert(world==wanted and mini==wanted,'Threading prerequisite mismatch between maps')
            end
            Check(false)
            completed[95026]=true; Check(false)
            active={92592}; done[92592]=true; Check(false)
            active={}; done={}; completed[92592]=true; Check(false)
            C_SkillInfo={GetNumSkillLines=function() return 1 end,GetSkillLineInfo=function() return {skillID=197,rank=250} end}
            UnitGUID=function() return 'Creature-0-1-0-0-265788-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=95769}} end}
            Fire('GOSSIP_SHOW'); Tick(140); Check(true,true)
            completed[95026]=nil; Check(false)
            ns.OpenQuestGuide(95769,'prereqs')
            assert(QuestLiteOptions.rows[1].button:IsShown())
            assert(QuestLiteOptions.guideInfo.text:find('Zet',1,true))
            local p={level=60,race=1,class=1,active={},skills={},skillsKnown=true,confirmed={[95769]=true}}
            quests[95769].preQuestSingle={999}; completed[999]=true
            assert(ns.test.Eligible(95769,p),'New native prerequisite did not supersede fallback')
            assert(not quests[95769].requiredSkill,'Unverified Tailoring rank invented')
        """)

    def test_verified_cave_hints_and_conditional_veteran_spawn_are_not_confused(self):
        self.check("""
            npcs[256627]={name='Elder Mistpaw',spawns={[12]={{22,30}}}}
            npcs[255009]={name='Veteran of the Third War',spawns={[12]={{40,30}}}}
            quests[94504]={name='Barkskin Beginnings',startedBy={{256627}},finishedBy={{256627}}}
            quests[92100]={name='Anywhere But Here',startedBy={{255009}},finishedBy={{255009}}}
            C_Reputation={GetFactionDataByID=function() return {currentStanding=0} end}
            assert(ns.GetQuestLocationHint(94504,'pickup')=='Inside cave: Barkskin Burrow')
            assert(ns.GetQuestLocation(94504):find('Inside cave: Barkskin Burrow',1,true))
            assert(ns.GetQuestLocationHint(92100,'pickup'):find('Forgotten Soldier',1,true))
            assert(ns.GetQuestLocationHint(92100,'turnin')==nil,'Spawn hint leaked to destination')
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
            for _,pin in ipairs(WorldMapFrame.pins) do
                if pin.quests[94504] then
                    pin:OnMouseEnter()
                    assert(table.concat(QuestLiteTooltip.lines,' '):find('Inside cave: Barkskin Burrow',1,true))
                end
                if pin.quests[92100] then
                    IsShiftKeyDown=function() return true end
                    pin:OnMouseEnter()
                    local text=table.concat(QuestLiteTooltip.lines,' ')
                    local _,count=text:gsub('Conditional spawn:','')
                    assert(count==1 and text:find('Forgotten Soldier',1,true),'Spawn hint duplicated or missing')
                end
            end
            for _,pin in pairs(ns.testMinimapActive) do
                if pin.data.quests[94504] then
                    pin:GetScript('OnEnter')(pin)
                    assert(table.concat(QuestLiteTooltip.lines,' '):find('Inside cave: Barkskin Burrow',1,true))
                end
            end
        """)

    def test_legacy_argent_dawn_pickups_wait_for_offers_and_keep_turnins(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[10]={name='Argent Dawn giver',spawns={[12]={{22,30}}}}
            local count=0
            local p={level=60,race=5,class=3,active={},skills={},skillsKnown=true}
            C_Reputation={GetFactionDataByID=function() return {currentStanding=42000} end}
            for id in pairs(ns.legacyArgentDawnQuests) do
                count=count+1
                quests[id]={name='Legacy Argent quest',startedBy={{10}},finishedBy={{10}},requiredMinRep={529,9000}}
                assert(not ns.test.Eligible(id,p),'Exalted reputation exposed legacy pickup '..id)
                p.confirmed={[id]=true}; assert(ns.test.Eligible(id,p)); p.confirmed=nil
                assert(ns.GetQuestSummary(id).availabilityNote:find('unconfirmed',1,true))
            end
            assert(count==25)
            quests[999]={name='Ordinary Argent quest',startedBy={{10}},requiredMinRep={529,9000}}
            assert(ns.test.Eligible(999,p),'Ordinary reputation quest hidden')
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted,keepOffer,ready)
                ns.RequestMap(nil,keepOffer and 'MAP_OPEN' or 'FORCE_REFRESH'); Tick(140)
                for id in pairs(ns.legacyArgentDawnQuests) do
                    local world,mini=false,false
                    for _,pin in ipairs(WorldMapFrame.pins) do
                        if pin.quests[id] then world=true; assert(pin.quests[id].kind==(ready and 'turnin' or 'pickup')) end
                    end
                    for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                    assert(world==not not wanted[id] and mini==not not wanted[id],'Legacy Argent map mismatch: '..id)
                end
            end
            Check({})
            UnitGUID=function() return 'Creature-0-1-0-0-10-000001' end
            local offered={{questID=9121},{questID=9224}}
            C_GossipInfo={GetAvailableQuests=function() return offered end}
            Fire('GOSSIP_SHOW'); Tick(140); Check({[9121]=true,[9224]=true},true)
            offered={}; Fire('GOSSIP_SHOW'); Tick(140); Check({},true)
            ns.db.filterAvailable=false; Check(ns.legacyArgentDawnQuests)
            ns.db.filterAvailable=true; active={9121,9224}; done[9121]=true; done[9224]=true
            Check({[9121]=true,[9224]=true},false,true)
            active={}; done={}; quests[9224].preQuestSingle={999}; p.confirmed={[9224]=true}
            assert(not ns.test.Eligible(9224,p),'Confirmed offer bypassed native chain')
            completed[999]=true; assert(ns.test.Eligible(9224,p))
        """)

    def test_sacred_flame_shows_before_npc_contact_without_objective_phial(self):
        self.check("""
            UnitLevel=function() return 20 end
            UnitRace=function() return 'Undead','Scourge',5 end
            UnitFactionGroup=function() return 'Horde' end
            npcs[4721]={name='Zangen Stonehoof',spawns={[12]={{22,30}}}}
            quests[1195]={name='The Sacred Flame',questLevel=25,requiredLevel=20,requiredRaces=8589934770,
                startedBy={{4721}},finishedBy={{4721}},requiredSourceItems={5867},nextQuestInChain=1196,
                objectivesText={'Return a Filled Etched Phial to Zangen Stonehoof.'}}
            quests[1196]={name='The Sacred Flame',requiredLevel=20,requiredRaces=8589934770,
                startedBy={{4721}},finishedBy={{4721}},preQuestSingle={1195},sourceItemId=5868}
            quests[88]={name='Real inventory gate',startedBy={{4721}},requiredSourceItems={5867}}
            items[5867]={name='Etched Phial'}
            C_Item={GetItemCount=function() return 0 end}
            local p={level=19,race=5,class=7,active={},skills={},skillsKnown=true}
            assert(not ns.test.Eligible(1195,p),'Sacred Flame leaked below level 20')
            p.level=20; assert(ns.test.Eligible(1195,p),'Objective phial blocks initial pickup')
            assert(not ns.test.Eligible(88,p),'Other quest inventory gate bypassed')
            assert(not ns.test.Eligible(1196,p),'Follow-up leaked before turn-in')
            p.race=1; assert(not ns.test.Eligible(1195,p),'Alliance pickup leaked'); p.race=5
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(first,second,turnin)
                ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
                for i,id in ipairs({1195,1196}) do
                    local world,mini=false,false
                    for _,pin in ipairs(WorldMapFrame.pins) do
                        if pin.quests[id] then world=true; if turnin and i==1 then assert(pin.quests[id].kind=='turnin') end end
                    end
                    for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                    local wanted=i==1 and first or i==2 and second
                    assert(world==wanted and mini==wanted,'Sacred Flame differs between maps')
                end
            end
            Check(true,false)
            assert(not ns.GetQuestDetailsText(1195):find('Required item: Etched Phial',1,true))
            assert(quests[1195].requiredSourceItems[1]==5867,'Native item list mutated')
            -- Additional or changed native pickup requirements must still apply.
            quests[1195].requiredSourceItems={5867,999}; Check(false,false)
            quests[1195].requiredSourceItems={999}; Check(false,false)
            quests[1195].requiredSourceItems=nil; Check(true,false)
            quests[1195].requiredSourceItems={5867}
            active={1195}; done[1195]=true; Check(true,false,true)
            active={}; done={}; completed[1195]=true; Check(false,true)
            completed[1195]=nil; ns.db.hiddenQuests[1195]=true; Check(false,false)
        """)

    def test_barkskin_beetles_deeproar_and_stonewatchers_need_matching_offers(self):
        self.check("""
            UnitLevel=function() return 60 end
            local standing=-735
            C_Reputation={GetFactionDataByID=function() return {name='Barkskin Burrow',currentStanding=standing} end}
            npcs[256629]={name='Dala Fairmaw',spawns={[12]={{22,30}}}}
            npcs[256627]={name='Elder Mistpaw',spawns={[12]={{22,30}}}}
            local ids={93834,95107,93832}
            for i,id in ipairs(ids) do
                local npc=i==1 and 256629 or 256627
                quests[id]={name='Barkskin quest',startedBy={{npc}},finishedBy={{npc}}}
            end
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted,keepOffer,ready)
                ns.RequestMap(nil,keepOffer and 'MAP_OPEN' or 'UPDATE_FACTION'); Tick(140)
                for _,id in ipairs(ids) do
                    local world,mini=false,false
                    for _,pin in ipairs(WorldMapFrame.pins) do
                        if pin.quests[id] then world=true; assert(pin.quests[id].kind==(ready and 'turnin' or 'pickup')) end
                    end
                    for _,pin in pairs(ns.testMinimapActive) do
                        if pin.data.quests[id] then mini=true end
                    end
                    assert(world==not not wanted[id] and mini==not not wanted[id],'Barkskin false pickup: '..id)
                end
            end
            for _,rank in ipairs({-3001,-3000,-735,0,3000,42000}) do standing=rank; Check({}) end
            standing=-735
            local giver=256629
            local offered={{questID=93834}}
            UnitGUID=function() return 'Creature-0-1-0-0-'..giver..'-000001' end
            C_GossipInfo={GetAvailableQuests=function() return offered end}
            Fire('GOSSIP_SHOW'); Tick(140); Check({[93834]=true},true)
            offered={}; Fire('GOSSIP_SHOW'); Tick(140); Check({},true)
            giver=256627; offered={{questID=95107}}
            Fire('GOSSIP_SHOW'); Tick(140); Check({[95107]=true},true)
            offered={{questID=93832}}
            Fire('GOSSIP_SHOW'); Tick(140); Check({[93832]=true},true)
            offered={}; Fire('GOSSIP_SHOW'); Tick(140); Check({},true)
            for _,id in ipairs(ids) do
                assert(ns.GetQuestSummary(id).availabilityNote:find('current NPC offer',1,true))
                assert(quests[id].requiredMinRep==nil and quests[id].preQuestSingle==nil,'Provider data mutated')
            end
            ns.db.filterAvailable=false; Check({[93834]=true,[95107]=true,[93832]=true})
            ns.db.filterAvailable=true; active=ids
            for _,id in ipairs(ids) do done[id]=true end
            standing=-6000; Check({[93834]=true,[95107]=true,[93832]=true},false,true)
        """)

    def test_barkskin_cave_pickups_hidden_while_hostile_but_intro_remains(self):
        self.check("""
            UnitLevel=function() return 60 end
            local ids={93832,93833,93834,94504,95107,95108,96666}
            npcs[10]={name='Cave elder',spawns={[12]={{22,30}}}}
            for _,id in ipairs(ids) do quests[id]={name='Cave quest',startedBy={{10}},finishedBy={{10}}} end
            quests[93952]={name='Balance Through Strength',startedBy={{10}},finishedBy={{10}}}
            local standing=-3001
            C_Reputation={GetFactionDataByID=function(id) assert(id==2747); return {name='Barkskin Burrow',currentStanding=standing} end}
            local p={level=60,race=1,class=1,active={[93952]=true},skills={},skillsKnown=true}
            for _,id in ipairs(ids) do assert(not ns.test.Eligible(id,p)) end
            p.active={}; assert(ns.test.Eligible(93952,p),'Rep-building introduction hidden')
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[94504] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[94504] then mini=true end end
                assert(world==wanted and mini==wanted,'Barkskin boundary differs between maps')
            end
            active={93952}; Fire('UPDATE_FACTION'); Tick(140); Check(false)
            standing=-3000; Fire('UPDATE_FACTION'); Tick(140); Check(true)
            assert(ns.GetQuestDetailsText(94504):find('Unfriendly',1,true))
            quests[94504].requiredMinRep={2747,3000}
            assert(not ns.test.Eligible(94504,p),'Stronger native rep requirement lost')
            standing=3000; assert(ns.test.Eligible(94504,p))
            standing=-5000; active={94504}; done[94504]=true
            Fire('QUEST_LOG_UPDATE'); Tick(140); Check(true)
            assert(not quests[93834].requiredMinRep,'Provider row mutated')
        """)

    def test_didier_caravan_writ_requires_offer_and_preserves_repeatable_turnin(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[16226]={name='Guard Didier',spawns={[12]={{22,30}}}}
            npcs[16212]={name='Dispatch Commander Metz',spawns={[12]={{22,30}}}}
            quests[9165]={name='Writ of Safe Passage',questLevel=60,requiredLevel=55,specialFlags=1,
                sourceItemId=22593,startedBy={{16226}},finishedBy={{16212}}}
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local row=pin.quests[9165]
                    if row then world=true; assert(row.kind==(ready and 'turnin' or 'pickup')) end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[9165] then mini=true end end
                assert(world==wanted and mini==wanted,'Didier caravan pickup differs between maps')
            end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(false)
            ns.OpenQuestGuide(9165)
            assert(QuestLiteOptions.guideInfo.text:find('Caravan-related quest',1,true))
            UnitGUID=function() return 'Creature-0-1-0-0-16226-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=9165}} end}
            Fire('GOSSIP_SHOW'); Tick(140); Check(true)
            C_GossipInfo.GetAvailableQuests=function() return {} end
            Fire('GOSSIP_SHOW'); Tick(140); Check(false)
            ns.db.filterAvailable=false; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(true)
            ns.db.filterAvailable=true; active={9165}; done[9165]=true
            Fire('QUEST_LOG_UPDATE'); Tick(140); Check(true,true)
            assert(quests[9165].sourceItemId==22593 and not quests[9165].preQuestSingle)
        """)

    def test_shift_hover_keeps_readable_objective_when_client_returns_bare_counter(self):
        self.check("""
            quests[100]={name='Zaeldarr the Outcast',questLevel=55,requiredLevel=50,
                objectivesText={"Bring Zaeldarr's Head to Caretaker Alen."}}
            local rows={{text='0/1'}}
            C_QuestLog.GetQuestObjectives=function() return rows end
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE')
            ns.ShowQuestDetails(tip,100,true)
            local text=table.concat(tip.lines,' ')
            assert(text:find("Bring Zaeldarr's Head to Caretaker Alen.",1,true))
            for _,line in ipairs(tip.lines) do assert(line~='0/1','Unlabelled client counter shown') end
            rows={{text="Bring Zaeldarr's Head to Caretaker Alen."},{text="0/1 Zaeldarr's Head"}}
            tip.lines={}; ns.ShowQuestDetails(tip,100,true)
            text=table.concat(tip.lines,' ')
            local _,count=text:gsub("Bring Zaeldarr's Head to Caretaker Alen%.",'')
            assert(count==1 and text:find("0/1 Zaeldarr's Head",1,true))
            rows={{text='0 / 1'},{text='   '},{text='1/1',finished=true}}
            tip.lines={}; ns.ShowQuestDetails(tip,100,true)
            assert(tip.lines[1]=="Bring Zaeldarr's Head to Caretaker Alen.")
        """)

    def test_quest_details_view_native_link_and_live_text_without_changing_log(self):
        self.check("""
            npcs[10]={name='Start giver',spawns={[12]={{22,30}}}}
            npcs[11]={name='Return giver',spawns={[12]={{40,50}}}}
            quests[100]={name='Example quest',questLevel=24,requiredLevel=19,
                objectivesText={'Collect the widget.'},requiredSkill={356,1},requiredSourceItems={500},
                startedBy={{10}},finishedBy={{11}}}
            items[500]={name='Widget key'}
            SelectQuestLogEntry=function() error('Changed selected quest') end
            ns.OpenQuestGuide(100,'details')
            local panel=QuestLiteOptions
            assert(panel.detailsScroll:IsShown() and not panel.rows[1].button:IsShown())
            assert(not panel.pageText:IsShown() and panel.questLink:IsShown())
            local text=panel.detailsText:GetText()
            assert(text:find('Collect the widget.',1,true) and text:find('Full quest text is not available',1,true))
            assert(text:find('Start giver',1,true) and text:find('Return giver',1,true))
            assert(text:find('Fishing, rank 1',1,true) and text:find('Widget key',1,true))
            local link=ns.GetQuestLink(100)
            assert(link:find('|Hquest:100:24|h[Example quest]|h',1,true))
            local before=#messages
            panel.questLink.scripts.OnClick(); assert(messages[#messages]:find('|Hquest:100:',1,true))
            local draft
            IsShiftKeyDown=function() return true end
            ChatEdit_InsertLink=function(value) draft=value; return true end
            panel.questLink.scripts.OnClick(); assert(draft==link and #messages==before+1)
            SendChatMessage=function() error('Sent chat without player action') end
            active={100}
            GetQuestLogQuestText=function(index) assert(index==1); return 'Full live story text.','Talk to the keeper.' end
            Fire('QUEST_LOG_UPDATE')
            text=panel.detailsText:GetText()
            assert(text:find('Full live story text.',1,true) and text:find('Talk to the keeper.',1,true))
            panel.guideModes.next.scripts.OnClick()
            assert(not panel.detailsScroll:IsShown() and panel.pageText:IsShown())
            ns.OpenOptions('filters'); assert(not panel.pages.guide:IsShown())
        """)

    def test_native_quest_link_prefers_client_and_details_handles_missing_text(self):
        self.check("""
            quests[100]={name='A quest',questLevel=10,objectivesText={'Known objective'}}
            local native='|cffffff00|Hquest:100:10:0|h[A quest]|h|r'
            GetQuestLink=function(id) return native end
            assert(ns.GetQuestLink(100)==native)
            GetQuestLink=function() return '|Hquest:999:10|h[Wrong quest]|h' end
            assert(ns.GetQuestLink(100):find('|Hquest:100:10',1,true))
            assert(ns.GetQuestLink(0/0)==nil)
            active={100}; GetQuestLogQuestText=function() error('Unavailable text') end
            assert(ns.GetQuestDetailsText(100):find('Known objective',1,true))
            ns.OpenQuestGuide(100,'details')
            ns.OpenQuestGuide(101,'details')
            assert(QuestLiteOptions.detailsScroll.scroll==0)
        """)

    def test_nami_ignores_hyjal_spawn_but_preserves_everlook_and_other_npcs(self):
        self.check("""
            UnitLevel=function() return 60 end
            local original=LibQuestieDB.Support.Get
            LibQuestieDB.Support.Get=function(name)
                if name=='ZoneDB' then return {private={areaIdToUiMapId={[616]=198,[618]=1452}}} end
                return original(name)
            end
            ns.InitDatabase()
            npcs[228216]={name='Nami',spawns={[616]={{60.1,61.18}},[618]={{61.33,36.92}}}}
            npcs[249235]={name='Kaylaena',spawns={[616]={{60.1,61.18}}}}
            quests[92008]={name='Premiere Parts',startedBy={{249235}},finishedBy={{228216}}}
            quests[84146]={name='Red Bag Blues',startedBy={{228216}}}
            quests[999]={name='Other Hyjal quest',startedBy={{249235}}}
            active={92008}; done[92008]=true
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(mapID,x,y,wanted)
                WorldMapFrame.mapID=mapID; miniMapID=mapID; miniPX,miniPY=x,y
                ns.RequestMap(nil,'FORCE_REFRESH'); Tick(160)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    if pin.quests[92008] then
                        world=true; assert(pin.quests[92008].kind=='turnin')
                        assert(math.abs(pin.quests[92008].x-.6133)<.000001 and math.abs(pin.quests[92008].y-.3692)<.000001)
                    end
                    if not wanted then assert(not pin.quests[84146],'Red Bag pickup leaked into Hyjal') end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[92008] then mini=true end end
                assert(world==wanted and mini==wanted,'Nami location differs between maps')
            end
            Check(198,.601,.6118,false)
            local other=false
            for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[999] then other=true end end
            assert(other,'Another NPC in Hyjal was removed')
            Check(1452,.6133,.3692,true)
            local location=ns.GetQuestLocation(92008)
            assert(location:find('61.3, 36.9',1,true),'Guide uses false Hyjal turn-in')
            assert(ns.GetQuestLocation(84146):find('61.3, 36.9',1,true),'Pickup guide uses false Hyjal spawn')
            active={}; done={}; completed[92008]=true
            Check(198,.601,.6118,false)
            assert(npcs[228216].spawns[616][1][1]==60.1 and npcs[228216].spawns[618][1][1]==61.33)
        """)

    def test_all_remote_contact_givers_require_their_own_offer_on_both_maps(self):
        self.check("""
            UnitLevel=function() return 60 end
            local refs={{91734,6522,'Andron Gant'},{91735,8659,"Jes'rimon"},{91737,4046,'Magatha Grimtotem'}}
            npcs[8587]={name='Jediga',spawns={[12]={{22,30}}}}
            for _,r in ipairs(refs) do
                npcs[r[2]]={name=r[3],spawns={[12]={{22,30}}}}
                local exclusive={}
                for _,other in ipairs(refs) do if other[1]~=r[1] then exclusive[#exclusive+1]=other[1] end end
                quests[r[1]]={name='Remote Contact',startedBy={{r[2]}},finishedBy={{8587}},exclusiveTo=exclusive}
            end
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(wanted,ready)
                for _,r in ipairs(refs) do
                    local world,mini=false,false
                    for _,pin in ipairs(WorldMapFrame.pins) do
                        local row=pin.quests[r[1]]
                        if row then world=true; assert(row.kind==(ready and 'turnin' or 'pickup')) end
                    end
                    for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[r[1]] then mini=true end end
                    assert(world==(wanted==true or wanted==r[1]) and mini==world,'Remote Contact giver mismatch: '..r[3])
                end
            end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(false)
            for _,r in ipairs(refs) do
                ns.ClearOfferObservations()
                UnitGUID=function() return 'Creature-0-1-0-0-'..r[2]..'-000001' end
                C_GossipInfo={GetAvailableQuests=function() return {{questID=r[1]}} end}
                Fire('GOSSIP_SHOW'); Tick(140); Check(r[1])
                assert(ns.GetQuestSummary(r[1]).availabilityNote:find(r[3],1,true))
                C_GossipInfo.GetAvailableQuests=function() return {} end
                Fire('GOSSIP_SHOW'); Tick(140); Check(false)
                active={r[1]}; done[r[1]]=true
                Fire('QUEST_LOG_UPDATE'); Tick(140); Check(r[1],true)
                active={}; done={}; Fire('QUEST_LOG_UPDATE'); Tick(140)
            end
            ns.db.filterAvailable=false; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(true)
        """)

    def test_magatha_remote_contact_requires_offer_without_invented_breadcrumb_gate(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[4046]={name='Magatha Grimtotem',spawns={[12]={{22,30}}}}
            npcs[8587]={name='Jediga',spawns={[12]={{40,30}}}}
            quests[91737]={name='Remote Contact',startedBy={{4046}},finishedBy={{8587}},exclusiveTo={91734,91735}}
            quests[3517]={name='Stealing Knowledge',startedBy={{8587}}}
            EnableMinimapMock(); ns.InitMinimap()
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local row=pin.quests[91737]
                    if row then world=true; assert(row.kind==(ready and 'turnin' or 'pickup')) end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[91737] then mini=true end end
                assert(world==wanted and mini==wanted,'Remote Contact differs between maps')
            end
            Check(false)
            ns.OpenQuestGuide(91737)
            assert(QuestLiteOptions.guideInfo.text:find('Stealing Knowledge',1,true))
            UnitGUID=function() return 'Creature-0-1-0-0-4046-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=91737}} end}
            completed[3517]=true
            Fire('GOSSIP_SHOW'); Tick(140); Check(true)
            C_GossipInfo.GetAvailableQuests=function() return {} end
            Fire('GOSSIP_SHOW'); Tick(140); Check(false)
            ns.db.filterAvailable=false; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140); Check(true)
            ns.db.filterAvailable=true; active={91737}; done[91737]=true
            Fire('QUEST_LOG_UPDATE'); Tick(140)
            -- Jediga's return is farther away: compare map outputs directly.
            local ready=false
            ns.BuildMap(1429,function(id,kind) if id==91737 then ready=kind=='turnin' end end,function() end)
            assert(ready,'Ready referral turn-in suppressed')
            assert(not quests[91737].breadcrumbForQuestId and not quests[3517].preQuestSingle,'Invented chain requirement')
        """)

    def test_xylem_verified_writ_order_is_npc_pickup_without_owned_writ(self):
        self.check("""
            npcs[8379]={name='Archmage Xylem',spawns={[12]={{22,30}}}}
            quests[94316]={name="Craftsman's Writ: Potion of Demonslaying",requiredLevel=1,
                startedBy={{8379},{},{264116}},finishedBy={{8379}},specialFlags=1}
            C_Item={GetItemCount=function() return 0 end}
            EnableMinimapMock(); ns.InitMinimap()
            ns.db.itemDropLocations=false; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(140)
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local row=pin.quests[94316]
                    if row then
                        world=true; assert(row.kind==(ready and 'turnin' or 'pickup') and row.dropStarter==nil)
                        pin:OnMouseEnter()
                        local text=table.concat(QuestLiteTooltip.lines,' ')
                        assert(not text:find('Use writ',1,true) and not text:find('use the writ item',1,true))
                    end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[94316] then mini=true end end
                assert(world==wanted and mini==wanted,'Xylem order differs between maps')
            end
            Check(true)
            ns.OpenQuestGuide(94316)
            assert(QuestLiteOptions.guideInfo.text:find('Completing it still requires',1,true))
            UnitGUID=function() return 'Creature-0-1-0-0-8379-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {} end}
            Fire('GOSSIP_SHOW'); Tick(140); Check(false)
            C_GossipInfo.GetAvailableQuests=function() return {{questID=94316}} end
            Fire('GOSSIP_SHOW'); Tick(140); Check(true)
            active={94316}; done[94316]=true; Fire('QUEST_LOG_UPDATE'); Tick(140); Check(true,true)
            assert(quests[94316].startedBy[3][1]==264116,'Provider starter item changed')
        """)

    def test_craftsmans_writ_requires_item_and_uses_delivery_reference_on_both_maps(self):
        self.check("""
            npcs[8379]={name='Archmage Xylem',spawns={[12]={{22,30}}}}
            items[264116]={name="Craftsman's Writ: Potion of Demonslaying"}
            quests[94317]={name="Craftsman's Writ: Potion of Demonslaying",questLevel=60,requiredLevel=1,
                startedBy={{8379},{},{264116}},finishedBy={{8379}},specialFlags=1}
            local owned=0
            C_Item={GetItemCount=function(id,includeBank)
                assert(id==264116 and includeBank==false)
                return owned
            end}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local function Check(wanted,ready)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do
                    local entry=pin.quests[94317]
                    if entry then
                        world=true
                        assert(entry.kind==(ready and 'turnin' or 'pickup'))
                        assert(ready and entry.dropStarter==nil or not ready and entry.dropStarter=='writ')
                        pin:OnMouseEnter()
                        local text=table.concat(QuestLiteTooltip.lines,' ')
                        if not ready then assert(text:find('Use writ',1,true) and text:find('use the writ item',1,true)) end
                    end
                end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[94317] then mini=true end end
                assert(world==wanted and mini==wanted,'Writ ownership mismatch between maps')
            end
            Check(false)
            owned=1; Fire('BAG_UPDATE_DELAYED'); Tick(120); Check(true)
            UnitGUID=function() return 'Creature-0-1-0-0-8379-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {} end}
            Fire('GOSSIP_SHOW'); Tick(120); Check(true)
            owned=0; Fire('BAG_UPDATE_DELAYED'); Tick(120); Check(false)
            ns.db.filterAvailable=false; ns.RequestMap(); Tick(120); Check(true)
            ns.db.filterAvailable=true; active={94317}; done[94317]=true
            ns.db.itemDropLocations=false; Fire('QUEST_LOG_UPDATE'); Tick(120); Check(true,true)
        """)

    def test_writ_unknown_inventory_is_not_an_available_pickup_and_other_quests_are_unchanged(self):
        self.check("""
            quests[94317]={startedBy={{8379},{},{264116}},requiredLevel=1}
            quests[900001]={startedBy={{8379},{},{264116}},sourceItemId=264116,requiredLevel=1}
            local player={level=60,race=96,class=3,active={},skills={}}
            C_Item={GetItemCount=function() error('Unavailable inventory') end}
            assert(not ns.test.Eligible(94317,player))
            assert(ns.test.Eligible(900001,player),'Generic mixed giver or provided item was reclassified')
            C_Item.GetItemCount=function() return 1 end
            assert(ns.test.Eligible(94317,player))
            assert(ns.test.Eligible(900001,player))
        """)

    def test_next_chain_merges_native_links_and_reverse_requirements_without_wrong_branches(self):
        self.check("""
            npcs[10]={name='Next giver',spawns={[12]={{22,30}}}}
            quests[1]={name='Current',nextQuestInChain=2}
            quests[2]={name='Explicit and reverse',preQuestSingle={1},startedBy={{10}}}
            quests[3]={name='Group branch',preQuestGroup={1,90},startedBy={{10}}}
            quests[4]={name='Alternative branch',preQuestSingle={1,91},startedBy={{10}}}
            quests[5]={name='Wrong class',preQuestSingle={1},requiredClasses=8}
            quests[6]={name='Wrong race',preQuestSingle={1},requiredRaces=2}
            quests[7]={name='Native single wins',preQuestSingle={90},preQuestGroup={1}}
            quests[8]={name='Grandchild only',preQuestSingle={2}}
            quests[9]={name='Unrelated'}
            quests[95183]={name='Local fallback rock',startedBy={{10}}}
            ns.chainPrerequisiteOverrides[95183]={1}
            local steps,more=ns.GetNextChainSteps(1)
            assert(#steps==4 and not more)
            local expected={2,3,4,95183}
            for index,entry in ipairs(steps) do
                assert(entry.id==expected[index] and entry.location:find('Next giver',1,true))
                assert(entry.action=='Follow-up')
            end
            quests[95183].preQuestSingle={90}
            assert(#ns.GetNextChainSteps(1)==3,'New native gate did not replace local fallback')
            active={2}; done[2]=true; completed[3]=true
            steps=ns.GetNextChainSteps(1)
            assert(steps[1].action=='Turn in' and steps[2].action=='Completed')
            assert(quests[2].preQuestSingle[1]==1 and #quests[3].preQuestGroup==2)
        """)

    def test_next_chain_ui_switches_drills_down_pages_and_handles_terminal_quests(self):
        self.check("""
            quests[1]={name='Start',nextQuestInChain=2}
            for id=2,26 do quests[id]={name='Branch '..id,preQuestSingle={1}} end
            quests[30]={name='End',preQuestSingle={2}}
            ns.OpenQuestGuide(1)
            local panel=QuestLiteOptions
            assert(panel.guideMode=='next' and #panel.chainSteps==20 and panel.chainMore)
            assert(panel.rows[1].button.questID==2 and panel.guideModes.next:IsShown())
            assert(panel.guideModes.next.text:find('|cffffd100',1,true))
            assert(panel.next:IsShown()); panel.next:GetScript('OnClick')(panel.next)
            assert(panel.page==2 and panel.rows[1].button.questID==6)
            panel.previous:GetScript('OnClick')(panel.previous)
            panel.rows[1].button:GetScript('OnClick')(panel.rows[1].button)
            assert(panel.selected==2 and panel.guideMode=='next' and panel.rows[1].button.questID==30)
            panel.guideModes.prereqs:GetScript('OnClick')(panel.guideModes.prereqs)
            assert(panel.rows[1].button.questID==1)
            panel.guideModes.next:GetScript('OnClick')(panel.guideModes.next)
            panel.rows[1].button:GetScript('OnClick')(panel.rows[1].button)
            assert(panel.selected==30 and panel.guideInfo.text:find('No known follow-up',1,true))
            assert(not panel.rows[1].button:IsShown())
            local count=#frames
            for i=1,5 do ns.OpenQuestGuide(1) end
            assert(#frames==count and #panel.rows==4,'Chain navigation allocated unbounded UI')
            active={2}; Fire('QUEST_LOG_UPDATE')
            assert(panel.chainSteps[1].action=='In quest log','Visible chain state did not refresh')
            done[2]=true; Fire('QUEST_LOG_UPDATE')
            assert(panel.chainSteps[1].action=='Turn in')
            completed[3]=true; Fire('QUEST_TURNED_IN',3)
            assert(panel.chainSteps[2].action=='Completed','Turn-in did not invalidate the guide cache')
        """)

    def test_step_one_rock_waits_for_might_makes_right_turnin_on_both_maps(self):
        self.check("""
            npcs[259988]={name='Gorgegut',spawns={[12]={{22,30}}}}
            npcs[263440]={name='Hamur',spawns={[12]={{24,30}}}}
            npcs[255829]={name='Clugfist',spawns={[12]={{26,30}}}}
            quests[95420]={name='Land of Giants',startedBy={{255829}},finishedBy={{255829}}}
            quests[95424]={name='Might Makes Right',startedBy={{255829}},finishedBy={{255829}},preQuestSingle={95420}}
            quests[95183]={name='Step One: Rock',startedBy={{259988,263440}},finishedBy={{263440}}}
            quests[96026]={name='Step Two: More Rock',startedBy={{263440}},preQuestSingle={95183}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local function Check(wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[95183] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[95183] then mini=true end end
                assert(world==wanted and mini==wanted,'Ogre introduction gating differs between maps')
            end
            Check(false)
            active={95420}; done[95420]=true; Fire('QUEST_LOG_UPDATE'); Tick(120); Check(false)
            local hints=table.concat(ns.GetPrerequisiteHints(95183),' ')
            assert(hints:find('Land of Giants',1,true) and hints:find('Clugfist',1,true))
            local player={active={},skills={},level=60,race=96,class=3,confirmed={[95183]=true}}
            assert(not ns.test.Eligible(95183,player),'Confirmed offer bypassed mandatory introduction')
            active={95424}; completed[95420]=true; Fire('QUEST_TURNED_IN',95420); Tick(120); Check(false)
            hints=table.concat(ns.GetPrerequisiteHints(95183),' ')
            assert(hints:find('Might Makes Right',1,true) and hints:find('Clugfist',1,true))
            done[95424]=true; Fire('QUEST_LOG_UPDATE'); Tick(120); Check(false)
            assert(not ns.test.Eligible(95183,player),'Confirmed offer bypassed unturned Might Makes Right')
            active={}; completed[95424]=true; Fire('QUEST_TURNED_IN',95424); Tick(120); Check(true)
            assert(not ns.test.Eligible(96026,player),'Second rock quest unlocked before first turn-in')
            completed[95420]=nil; completed[95424]=nil; active={95183}; done[95183]=true; Fire('QUEST_LOG_UPDATE'); Tick(120)
            Check(true) -- Ready turn-in remains visible even with an absent legacy prerequisite flag.
            active={}; done={}; ns.db.filterAvailable=false; ns.RequestMap(); Tick(120); Check(true)
            quests[95183].preQuestSingle={123}; completed[123]=true; ns.db.filterAvailable=true
            assert(ns.test.Eligible(95183,player),'Fallback overruled newer native requirement')
        """)

    def test_prerequisite_guidance_uses_faction_route_pickup_or_turnin_and_name_lookup(self):
        self.check("""
            npcs[10]={name='Kreza Darkthorn',spawns={[12]={{59.8,46.0}}}}
            npcs[11]={name='Friz Frazzlespark',spawns={[12]={{77.1,52.9}}}}
            npcs[12]={name='Watcher Cornelius',spawns={[12]={{59.5,63.9}}}}
            quests[93788]={name='Borrowed Blades',startedBy={{10}}}
            quests[93976]={name='The Goblin Trader',requiredRaces=8589934770,startedBy={{10}},finishedBy={{11}}}
            quests[94925]={name='A Fur Trade',startedBy={{12}}}
            quests[94928]={name='A Few Furs for Friz',requiredRaces=4294967373,startedBy={{12}},finishedBy={{11}}}
            quests[95288]={name="Smuggler's Paradise"}
            UnitRace=function() return 'Skyborne','Skyborne',96 end
            local lines=ns.GetPrerequisiteHints(95288)
            local text=table.concat(lines,' ')
            assert(#lines==2 and lines[1]:find('Borrowed Blades',1,true) and lines[2]:find('The Goblin Trader',1,true))
            assert(text:find('Kreza Darkthorn',1,true) and text:find('59.8, 46.0',1,true))
            assert(not text:find('A Few Furs',1,true),'Opposite faction branch suggested')
            completed[93788]=true; active={93976}; done[93976]=true
            text=table.concat(ns.GetPrerequisiteHints(95288),' ')
            assert(text:find('Turn in',1,true) and text:find('Friz Frazzlespark',1,true))
            completed[93976]=true; active={}
            assert(#ns.GetPrerequisiteHints(95288)==0,'Completed lead still listed')
            completed[93976]=nil; completed[93788]=nil
            UnitRace=function() return 'Skyborne','Skyborne',95 end
            text=table.concat(ns.GetPrerequisiteHints(95288),' ')
            assert(text:find('A Fur Trade',1,true) and text:find('A Few Furs for Friz',1,true))
            assert(not text:find('The Goblin Trader',1,true))
            messages={}; SlashCmdList.QUESTLITE("prereq Smuggler's Paradise")
            assert(table.concat(messages,' '):find('Watcher Cornelius',1,true))
            local tip=CreateFrame('GameTooltip'); tip.lines={}
            ns.ShowQuestDetails(tip,95288,true)
            assert(table.concat(tip.lines,' '):find('Missing quest turn%-ins:'))
        """)

    def test_prerequisite_guidance_bounds_cycles_and_honors_native_and_exclusive_groups(self):
        self.check("""
            quests[1]={name='First',preQuestSingle={2}}
            quests[2]={name='Second',preQuestSingle={1}}
            assert(#ns.GetPrerequisiteHints(1)<=11,'Cycle made an unbounded route')
            for id=1,30 do quests[id]={name='Step '..id,preQuestSingle={id+1}} end
            local hints=ns.GetPrerequisiteHints(1)
            assert(#hints<=11 and hints[#hints]:find('limit reached',1,true))
            quests[95288]={preQuestGroup={200,201}}
            quests[200]={name='Native first',exclusiveTo={202}}
            quests[201]={name='Native second'}
            completed[202]=true; completed[201]=true
            assert(#ns.GetPrerequisiteHints(95288)==0,'Completed exclusive alternative still listed')
            local player={active={},skills={},level=60,race=96,class=3,confirmed={[95288]=true}}
            assert(ns.test.Eligible(95288,player),'Native requirements lost precedence')
            completed[201]=nil
            hints=ns.GetPrerequisiteHints(95288)
            assert(#hints==1 and hints[1]:find('Native second',1,true))
            assert(not ns.test.Eligible(95288,player))
        """)

    def test_smugglers_paradise_requires_either_faction_lead_turned_in_and_yields_to_native(self):
        self.check("""
            quests[95288]={name="Smuggler's Paradise"}
            for _,race in ipairs({95,96}) do
                local player={active={},skills={},level=50,race=race,class=3,confirmed={[95288]=true}}
                assert(not ns.test.Eligible(95288,player),'Unintroduced character saw Smuggler pickup')
                local previous=race==96 and 93976 or 94928
                player.active[previous]=true; done[previous]=true
                assert(not ns.test.Eligible(95288,player),'Accepted/objective-ready lead bypassed turn-in')
                player.active={}; completed[previous]=true
                assert(ns.test.Eligible(95288,player),'One faction lead did not unlock Smuggler pickup')
                completed[previous]=nil; done[previous]=nil
            end
            quests[95288].preQuestSingle={123}; completed[123]=true
            local player={active={},skills={},level=50,race=96,class=3,confirmed={[95288]=true}}
            assert(ns.test.Eligible(95288,player),'Stale OR fallback overrode newer native predecessor')
            quests[95288].preQuestSingle=nil; quests[95288].preQuestGroup={123,124}
            assert(not ns.test.Eligible(95288,player),'Native AND lost second requirement')
            completed[124]=true; assert(ns.test.Eligible(95288,player))
        """)

    def test_smugglers_paradise_chain_transition_reaches_both_maps(self):
        self.check("""
            npcs[255897]={name='Friz Frazzlespark',spawns={[12]={{22,30}}}}
            quests[95288]={name="Smuggler's Paradise",startedBy={{255897}},finishedBy={{255897}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local function Check(wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[95288] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[95288] then mini=true end end
                assert(world==wanted and mini==wanted,'Smuggler chain differs between maps')
            end
            Check(false)
            active={93976}; done[93976]=true; Fire('QUEST_LOG_UPDATE'); Tick(120); Check(false)
            completed[93976]=true; active={}; Fire('QUEST_TURNED_IN',93976); Tick(120); Check(true)
            completed[93976]=nil; active={95288}; done[95288]=true; Fire('QUEST_LOG_UPDATE'); Tick(120)
            Check(true) -- Ready turn-ins are not filtered by pickup prerequisites.
            active={}; done={}; ns.db.filterAvailable=false; ns.RequestMap(); Tick(120); Check(true)
        """)

    def test_darkspear_pvp_variants_without_tags_hide_on_both_maps_and_keep_turnins(self):
        self.check("""
            local ids={98887,98888,98889,98890,98891,98893,98895,98896,98897,98898,98899,98901,
                98903,98904,98905,98906,98907,98908}
            C_QuestLog.GetQuestTagInfo=function() return {tagID=0} end
            npcs[15350]={name='Warbringer',spawns={[12]={{22,30}}}}
            for _,id in ipairs(ids) do
                quests[id]={name='Battleground quest '..id,startedBy={{15350}},finishedBy={{15350}}}
                assert(ns.IsPvPQuest(id),'Missing Darkspear variant '..id)
            end
            quests[1]={name='Ordinary quest from same NPC',startedBy={{15350}}}
            assert(not ns.IsPvPQuest(1),'NPC identity incorrectly inferred PvP')
            assert(not ns.IsPvPQuest(98913),'Unplaced care-package record classified by zone alone')
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            assert(WorldMapFrame.pins[1].quests[98890])
            ns.db.hidePvPQuests=true; ns.RequestMap(); Tick(120)
            for _,pin in ipairs(WorldMapFrame.pins) do
                assert(pin.quests[1]); for _,id in ipairs(ids) do assert(not pin.quests[id]) end
            end
            for _,pin in pairs(ns.testMinimapActive) do
                assert(pin.data.quests[1]); for _,id in ipairs(ids) do assert(not pin.data.quests[id]) end
            end
            local player={active={},skills={},level=60,race=96,class=3,confirmed={}}
            for _,strict in ipairs({true,false}) do
                ns.db.filterAvailable=strict
                for _,id in ipairs(ids) do
                    player.confirmed[id]=true
                    assert(not ns.test.Eligible(id,player),'Offer/broad shortcut restored PvP '..id)
                end
            end
            active={98890}; done[98890]=true; Fire('QUEST_LOG_UPDATE'); Tick(120)
            assert(WorldMapFrame.pins[1].quests[98890].kind=='turnin')
            active={}; done={}; Fire('QUEST_LOG_UPDATE'); Tick(120)
            ns.db.hidePvPQuests=false; ns.RequestMap(); Tick(120)
            for _,id in ipairs(ids) do assert(WorldMapFrame.pins[1].quests[id],'PvP re-enable lost '..id) end
        """)

    def test_cloth_donation_toggle_refreshes_both_maps_and_preserves_other_pickups_and_turnins(self):
        self.check("""
            npcs[10]={name='Cloth quartermaster',spawns={[12]={{22,30}}}}
            for _,id in ipairs({7791,7796,99191,99200}) do
                quests[id]={name='Donation '..id,startedBy={{10}},finishedBy={{10}}}
            end
            quests[1]={name='A cloth crafting task',startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local key=ns.GetMapStateKey()
            local function Check(id,wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted and mini==wanted,'Cloth toggle failed on a map '..id)
            end
            Check(7791,true); Check(7796,true); Check(99191,true); Check(99200,true)
            SlashCmdList.QUESTLITE('cloth'); Tick(120)
            assert(ns.db.hideClothQuests and ns.GetMapStateKey()~=key)
            Check(7791,false); Check(7796,false); Check(99191,false); Check(99200,false); Check(1,true)
            ns.db.filterAvailable=false
            local player={active={},skills={},level=60,race=96,class=3,confirmed={[7791]=true}}
            assert(not ns.test.Eligible(7791,player),'Broad mode or confirmed offer bypassed cloth setting')
            ns.db.filterAvailable=true
            active={7791}; done[7791]=true; Fire('QUEST_LOG_UPDATE'); Tick(120)
            Check(7791,true)
            active={}; done={}; Fire('QUEST_LOG_UPDATE'); Tick(120)
            SlashCmdList.QUESTLITE('cloth'); Tick(120)
            Check(7791,true); Check(7796,true); Check(99191,true); Check(99200,true)
        """)

    def test_pvp_pickup_option_updates_both_maps_keeps_turnins_and_rechecks_tags(self):
        self.check("""
            ns.questTagOverrides={[4]=81,[5]=41}
            local tags={[1]=41,[2]=81,[4]=41}
            C_QuestLog.GetQuestTagInfo=function(id) return tags[id] and {tagID=tags[id]} end
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            for id=1,5 do quests[id]={name='Quest '..id,startedBy={{10}},finishedBy={{10}}} end
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local key=ns.GetMapStateKey()
            local function Visible(id,wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted and mini==wanted,'PvP option failed on a map '..id)
            end
            Visible(1,true); Visible(5,true)
            SlashCmdList.QUESTLITE('pvp'); Tick(120)
            assert(ns.db.hidePvPQuests and ns.GetMapStateKey()~=key)
            Visible(1,false); Visible(2,true); Visible(3,true); Visible(4,true); Visible(5,false)
            local player={active={},skills={},level=10,race=1,class=1,confirmed={[1]=true}}
            ns.db.filterAvailable=false
            assert(not ns.test.Eligible(1,player),'Broad mode or offer bypassed PvP option')
            ns.db.filterAvailable=true
            tags[3]=41; Fire('QUEST_DATA_LOAD_RESULT',3,true); Tick(120)
            Visible(3,false)
            active={1}; done[1]=true; Fire('QUEST_LOG_UPDATE'); Tick(120)
            Visible(1,true)
            active={}; done={}; Fire('QUEST_LOG_UPDATE'); Tick(120)
            SlashCmdList.QUESTLITE('pvp'); Tick(120)
            Visible(1,true); Visible(3,true); Visible(5,true)
        """)

    def test_pvp_tag_legacy_unknown_errors_and_secret_values_are_safe(self):
        self.check("""
            ns.questTagOverrides={}
            GetQuestTagInfo=function(id) return id==1 and 41 or 81,'tag' end
            C_QuestLog.GetQuestTagInfo=nil
            assert(ns.IsPvPQuest(1) and not ns.IsPvPQuest(2))
            C_QuestLog.GetQuestTagInfo=function() return nil end
            assert(not ns.IsPvPQuest(1),'Nil modern tag was guessed from legacy data')
            C_QuestLog.GetQuestTagInfo=function() error('unavailable') end
            assert(not ns.IsPvPQuest(1))
            C_QuestLog.GetQuestTagInfo=function() return {tagID=41} end
            issecretvalue=function(value) return value==41 end
            assert(not ns.IsPvPQuest(1),'Secret tag used for a comparison')
        """)

    def test_marker_hide_and_restore_refresh_both_maps_keep_other_quests_and_turnins(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{22,30},{23,30}}}}
            quests[1]={name='Keep quest',startedBy={{10}}}
            quests[2]={name='Hide quest',startedBy={{10}},finishedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local pin=WorldMapFrame.pins[1]
            pin:GetScript('OnMouseUp')(pin,'RightButton')
            assert(QuestLiteQuestPicker:IsShown() and #QuestLiteQuestPicker.ids==2)
            for _,button in ipairs(QuestLiteQuestPicker.rows) do
                if button.questID==2 then button:GetScript('OnClick')(button); break end
            end
            Tick(120)
            assert(ns.db.hiddenQuests[2] and not ns.db.hiddenQuests[1])
            for _,p in ipairs(WorldMapFrame.pins) do assert(p.quests[1] and not p.quests[2]) end
            for _,p in pairs(ns.testMinimapActive) do assert(p.data.quests[1] and not p.data.quests[2]) end
            ns.db.filterAvailable=false; ns.RequestMap(); Tick(120)
            for _,p in ipairs(WorldMapFrame.pins) do assert(not p.quests[2],'Broad mode restored user-hidden quest') end
            active={2}; done[2]=true; Fire('QUEST_LOG_UPDATE'); Tick(120)
            local ready=false
            for _,p in ipairs(WorldMapFrame.pins) do if p.quests[2] then ready=true; assert(p.quests[2].kind=='turnin') end end
            assert(ready,'Manual pickup hiding removed a ready turn-in')
            active={}; done={}; Fire('QUEST_LOG_UPDATE'); Tick(120)
            SlashCmdList.QUESTLITE('hidden')
            assert(QuestLiteQuestPicker.rows[1].questID==2 and QuestLiteQuestPicker.restoring)
            QuestLiteQuestPicker.rows[1]:GetScript('OnClick')(QuestLiteQuestPicker.rows[1]); Tick(120)
            assert(not ns.db.hiddenQuests[2])
            local found=false
            for _,p in ipairs(WorldMapFrame.pins) do if p.quests[2] then found=true end end
            assert(found,'Restoring did not refresh cached markers')
            local mini=select(2,next(ns.testMinimapActive))
            mini:GetScript('OnMouseUp')(mini,'RightButton')
            assert(QuestLiteQuestPicker:IsShown(),'Minimap did not open picker')
        """)

    def test_hide_picker_pages_are_bounded_and_single_shift_click_has_undo(self):
        self.check("""
            npcs[10]={name='Crowded giver',spawns={[12]={{22,30}}}}
            for id=1,30 do quests[id]={name=string.format('Quest %02d',id),startedBy={{10}}} end
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local pin=WorldMapFrame.pins[1]
            pin:GetScript('OnMouseUp')(pin,'RightButton')
            assert(#QuestLiteQuestPicker.rows==12 and #QuestLiteQuestPicker.ids==30)
            local nextButton
            for _,frame in ipairs(frames) do if frame.text=='Next' then nextButton=frame end end
            assert(nextButton); nextButton:GetScript('OnClick')(nextButton)
            assert(QuestLiteQuestPicker.page==2 and QuestLiteQuestPicker.rows[1].questID==13)
            local before=#frames
            pin:GetScript('OnMouseUp')(pin,'RightButton')
            assert(#frames==before,'Picker leaked frames')
            QuestLiteQuestPicker.rows[1]:GetScript('OnClick')(QuestLiteQuestPicker.rows[1]); Tick(120)
            SlashCmdList.QUESTLITE('unhide all'); Tick(120)
            assert(not next(ns.db.hiddenQuests))
            pin=WorldMapFrame.pins[1]
            pin.data={quests={[1]={kind='pickup'}}}
            IsShiftKeyDown=function() return true end
            pin:GetScript('OnMouseUp')(pin,'LeftButton'); Tick(120)
            assert(ns.db.hiddenQuests[1])
            SlashCmdList.QUESTLITE('unhide 1'); Tick(120)
            assert(not ns.db.hiddenQuests[1])
            pin=WorldMapFrame.pins[1]; pin.data={quests={[1]={kind='turnin'}}}
            pin:GetScript('OnMouseUp')(pin,'LeftButton')
            assert(not ns.db.hiddenQuests[1],'Turn-in click hid a pickup')
        """)

    def test_hidden_quest_settings_validate_persist_and_defer_map_mutation_in_combat(self):
        self.check("""
            ns.db=nil; QuestLiteDB={hiddenQuests={[635]=true,[2]=false,foo=true,[-1]=true,[1.5]=true}}
            ns.LoadSettings()
            assert(ns.db.hiddenQuests[635] and not ns.db.hiddenQuests.foo and not ns.db.hiddenQuests[2])
            assert(not ns.db.hiddenQuests[-1] and not ns.db.hiddenQuests[1.5])
            ns.db=nil; ns.LoadSettings(); assert(ns.db.hiddenQuests[635])
            npcs[10]={spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}; ns.RequestMap(); Tick(120)
            local acquire=WorldMapFrame.AcquirePin
            WorldMapFrame.AcquirePin=function(self,...) assert(not combat); return acquire(self,...) end
            combat=true; Fire('PLAYER_REGEN_DISABLED')
            ns.SetQuestHidden(1,true); Tick(120); assert(ns.db.hiddenQuests[1])
            combat=false; Fire('PLAYER_REGEN_ENABLED'); Tick(120)
            assert(#WorldMapFrame.pins==0)
            ns.SetQuestHidden(1,false); Tick(120); assert(#WorldMapFrame.pins==1)
        """)

    def test_item_drop_location_toggle_refreshes_both_maps_and_keeps_npc_turnins(self):
        self.check("""
            npcs[10]={name='Drop source',spawns={[12]={{22,30}}}}
            npcs[11]={name='Normal giver',spawns={[12]={{22,30}}}}
            items[4614]={name='Pendant of Myzrael',npcDrops={10}}
            items[100]={name='Contained starter',itemDrops={4614}}
            quests[635]={name='Crystal in the Mountains',startedBy={{},{},{4614}},finishedBy={{11}}}
            quests[2]={name='Mixed sources',startedBy={{11},{},{100}}}
            quests[3]={name='Ordinary pickup',startedBy={{11}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(150)
            local initialKey=ns.GetMapStateKey()
            local function Count(id)
                local world,mini=0,0
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=world+1 end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=mini+1 end end
                return world,mini
            end
            assert(Count(635)>0)
            SlashCmdList.QUESTLITE('drops'); Tick(150)
            assert(not ns.db.itemDropLocations and ns.GetMapStateKey()~=initialKey)
            local world,mini=Count(635); assert(world==0 and mini==0,'Drop markers survived cached refresh')
            world,mini=Count(2); assert(world>0 and mini>0,'Mixed quest lost its NPC pickup')
            world,mini=Count(3); assert(world>0 and mini>0,'Normal pickup disappeared')
            local dropReads=0; local original=LibQuestieDB.Item.npcDrops
            LibQuestieDB.Item.npcDrops=function(...) dropReads=dropReads+1; return original(...) end
            ns.BuildMap(1429,function() end,function() end)
            assert(dropReads==0,'Hidden item sources were still expanded')
            active={635}; done[635]=true; Fire('QUEST_LOG_UPDATE'); Tick(150)
            world,mini=Count(635); assert(world>0 and mini>0,'Ready turn-in hidden with drop sources')
            active={}; done={}; Fire('QUEST_LOG_UPDATE'); Tick(150)
            SlashCmdList.QUESTLITE('drops'); Tick(150)
            world,mini=Count(635); assert(world>0 and mini>0,'Re-enabled sources did not return')
        """)

    def test_item_drop_world_markers_are_bounded_without_losing_nearby_minimap_sources(self):
        self.check("""
            local coast,otherCoast={},{}
            for i=1,100 do coast[i]={20,i}; otherCoast[i]={70,i} end
            npcs[10]={name='Coastal murloc',spawns={[12]=coast}}
            npcs[11]={name='Other creature',spawns={[12]=otherCoast}}
            npcs[12]={name='Ordinary giver',spawns={[12]={{80,50}}}}
            items[1357]={name="Captain Sander's Treasure Map",npcDrops={10}}
            items[100]={name='Other starter',npcDrops={11}}
            quests[136]={name="Captain Sander's Hidden Treasure",startedBy={{},{},{1357}}}
            quests[137]={name='Other drop quest',startedBy={{},{},{100}}}
            quests[200]={name='Normal pickup',startedBy={{12}}}
            EnableMinimapMock(); miniPY=.9; ns.InitMinimap(); ns.RequestMap(); Tick(150)
            local counts={[136]=0,[137]=0,[200]=0}
            for _,pin in ipairs(WorldMapFrame.pins) do
                for id in pairs(pin.quests) do counts[id]=counts[id]+1 end
                if pin.quests[136] then
                    assert(pin.quests[136].dropStarter)
                    pin:OnMouseEnter()
                    assert(table.concat(QuestLiteTooltip.lines,' '):find('Item drop',1,true))
                end
            end
            assert(counts[136]>0 and counts[136]<=3 and counts[137]>0 and counts[137]<=3)
            assert(counts[200]==1,'Ordinary giver lost while compacting drop sources')
            local nearby=false
            for _,pin in pairs(ns.testMinimapActive) do
                if pin.data.quests[136] then nearby=true; assert(pin.data.quests[136].dropStarter) end
            end
            assert(nearby,'World-map representatives removed nearby minimap sources')
            local raw=0
            ns.BuildMap(1429,function(id,kind,label,x,y,confirmed,zone,sx,sy,drop)
                if id==136 then raw=raw+1; assert(drop) end
                if id==200 then assert(not drop,'Starter flag leaked into ordinary giver') end
            end,function() end)
            assert(raw==100,'Full source data was discarded before minimap range checks')
        """)

    def test_minimap_drop_starters_show_one_stable_in_range_source_per_quest(self):
        self.check("""
            local sources={}
            for i=1,100 do sources[i]={20+i/10,30} end
            sources[101]={80,30}
            npcs[10]={name='Murloc',spawns={[12]=sources}}
            npcs[11]={name='Regular giver',spawns={[12]={{23,32}}}}
            npcs[12]={name='Second drop source',spawns={[12]={{27,31}}}}
            items[100]={name='Treasure map',npcDrops={10}}
            items[101]={name='Other starter',npcDrops={12}}
            quests[1]={name='Treasure',startedBy={{},{},{100}}}
            quests[2]={name='Regular quest',startedBy={{11}}}
            quests[3]={name='Another drop quest',startedBy={{},{},{101}}}
            local scans=0; local original=ns.BuildMap
            ns.BuildMap=function(...) scans=scans+1; return original(...) end
            EnableMinimapMock(); ns.InitMinimap(); Tick(150)
            local function Find(id)
                local count,pin=0,nil
                for _,candidate in pairs(ns.testMinimapActive) do
                    if candidate.data.quests[id] then count=count+1; pin=candidate end
                end
                return count,pin
            end
            local count,pin=Find(1); assert(count==1,'Drop source swarm not condensed')
            assert(Find(2)==1 and Find(3)==1,'Other quests lost while compacting')
            pin:GetScript('OnEnter')(pin)
            local anchorX=pin.data.x; local scansBefore=scans
            miniPX=.245; Tick(6)
            local movedCount,moved=Find(1)
            assert(movedCount==1 and moved==pin and moved.data.x==anchorX,'Source switched despite visible anchor')
            assert(QuestLiteTooltip:IsShown() and QuestLiteTooltip:GetOwner()==pin)
            cvars.rotateMinimap='1'; miniFacing=.5; miniRadius=120; Tick(6)
            assert(select(2,Find(1))==pin,'Rotation or zoom replaced visible source')
            cvars.rotateMinimap='0'; miniRadius=100; miniPX=.34; Tick(6)
            count,pin=Find(1)
            assert(count==1 and pin.data.x~=anchorX,'Did not replace out-of-range source')
            miniPX=.5; Tick(6); assert(Find(1)==0,'Out-of-range starter left an edge icon')
            miniPX=.8; Tick(6)
            count,pin=Find(1)
            assert(count==1 and pin.data.x==.8,'Distant local source lost to world-map reduction')
            assert(scans==scansBefore,'Movement triggered database scans')
        """)

    def test_skyborne_actual_race_ids_use_provider_masks_on_both_maps(self):
        self.check("""
            LibQuestieDB.Enum=LibQuestieDB.Enum or {}
            LibQuestieDB.Enum.raceMaskById={[1]=1,[5]=16,[95]=4294967296,[96]=8589934592}
            UnitLevel=function() return 10 end
            UnitClass=function() return 'Hunter','HUNTER',3 end
            local race=95
            UnitRace=function() return 'Skyborne','Skyborne',race end
            UnitFactionGroup=function() return race==95 and 'Alliance' or 'Horde' end
            npcs[252389]={name="Quel'ana Quickgale",friendlyToFaction='AH',spawns={[12]={{22,30}}}}
            quests[94978]={name='Taming the Beast',questLevel=10,requiredLevel=10,
                requiredClasses=4,requiredRaces=12884901888,startedBy={{252389}},finishedBy={{252389}}}
            quests[2]={name='Alliance quest',requiredRaces=4294967296,startedBy={{252389}}}
            quests[3]={name='Horde quest',requiredRaces=8589934592,startedBy={{252389}}}
            quests[94979]={name='Later taming step',requiredClasses=4,requiredRaces=12884901888,
                preQuestSingle={94978},startedBy={{252389}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(id,wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted and mini==wanted,'Skyborne visibility wrong '..id..' race '..race)
            end
            Check(94978,true); Check(94979,false); Check(2,true); Check(3,false)
            race=96; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            Check(94978,true); Check(94979,false); Check(2,false); Check(3,true)
            for _,id in ipairs({95,96}) do
                local player={active={},skills={},level=10,race=id,class=3,confirmed={[94978]=true}}
                assert(ns.test.Eligible(94978,player),'Confirmed Skyborne hunter rejected')
                player.class=1; assert(not ns.test.Eligible(94978,player),'Wrong class admitted')
                player.class=3; player.race=1
                assert(not ns.test.Eligible(94978,player),'Non-Skyborne admitted')
            end
            settings.filterAvailable:Change(false); Tick(100)
            Check(94978,true); Check(2,false); Check(3,true)
            for _,raceID in ipairs({33,34,97}) do
                local player={active={},skills={},level=10,race=raceID,class=3}
                assert(not ns.test.Eligible(94978,player),'Bit position treated as a playable race ID')
            end
        """)

    def test_skyborne_hunter_referral_remains_valid_after_completed_pet_training(self):
        self.check("""
            UnitLevel=function() return 10 end
            UnitRace=function() return 'Skyborne','Skyborne',95 end
            UnitClass=function() return 'Hunter','HUNTER',3 end
            npcs[254084]={name='Elayaa Easewind',spawns={[12]={{22,30}}}}
            npcs[252389]={name="Quel'ana Quickgale",spawns={[12]={{24,30}}}}
            quests[94007]={name='Taming the Beast referral',requiredRaces=12884901888,requiredClasses=4,
                startedBy={{254084}},finishedBy={{252389}}}
            quests[94978]={name='Taming the Beast first tame',requiredRaces=12884901888,requiredClasses=4,
                startedBy={{252389}},finishedBy={{252389}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(id,wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted and mini==wanted,'Wrong Hunter breadcrumb visibility '..id)
            end
            Check(94007,true); Check(94978,true) -- The referral may be skipped.
            active={94007}; done[94007]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(94007,true); Check(94978,true) -- No native restriction links the two.
            active={}; completed[94007]=true; Fire('QUEST_TURNED_IN',94007); Tick(100)
            Check(94007,false); Check(94978,true)
            completed={}; active={94978}; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(94007,true); Check(94978,false)
            local player={active={[94978]=true},skills={},level=10,race=95,class=3,confirmed={[94007]=true}}
            assert(ns.test.Eligible(94007,player),'Confirmed valid referral hidden during taming')
            player.active={}; completed[94978]=true
            assert(ns.test.Eligible(94007,player),'Completed tame incorrectly hid valid referral')
            completed[94979]=true; completed[94013]=true; completed[94050]=true
            active={}; Fire('QUEST_TURNED_IN',94978); Tick(100)
            Check(94007,true); Check(94978,false)
            settings.filterAvailable:Change(false); Tick(100)
            Check(94007,true)
            settings.filterAvailable:Change(true); Tick(100)
            Check(94007,true)
            completed={}; player.confirmed={[94978]=true}; player.active={[94007]=true}
            assert(ns.test.Eligible(94978,player),'Invented breadcrumb restriction blocked taming')
            player.active={}; assert(ns.test.Eligible(94978,player),'Referral incorrectly became mandatory')
        """)

    def test_legacy_soft_target_cleanup_restores_owned_values_and_late_sync(self):
        self.check("""
            ns.db.savedCVars={SoftTargetInteract='0',SoftTargetNameplateInteract='0',
                SoftTargetInteractRange='10',SoftTargetInteractArc='0',SoftTargetInteractOnlyInRange='1',
                SoftTargetIconGameObject='0'}
            ns.db.sparkleOre=true; ns.db.sparkleOther=true
            cvars.SoftTargetInteract='3'; cvars.SoftTargetNameplateInteract='1'
            cvars.SoftTargetInteractRange='60'; cvars.SoftTargetInteractArc='2'
            cvars.SoftTargetInteractOnlyInRange='0'; cvars.SoftTargetIconGameObject='1'
            ns.db=nil; ns.LoadSettings()
            assert(ns.db.sparkleOre==nil and ns.db.sparkleOther==nil)
            Fire('PLAYER_LOGIN')
            assert(cvars.SoftTargetInteract=='0' and cvars.SoftTargetInteractRange=='10')
            assert(cvars.SoftTargetNameplateInteract=='0' and cvars.SoftTargetIconGameObject=='0')
            assert(ns.db.savedCVars,'Originals discarded before delayed sync pass')
            cvars.SoftTargetInteract='3'; cvars.SoftTargetInteractRange='60'
            Tick(110)
            assert(cvars.SoftTargetInteract=='0' and cvars.SoftTargetInteractRange=='10')
            assert(ns.db.savedCVars==nil and cvars.outlineModeShowLootEffectWhenDisabled=='1')
            local before=#writes; Tick(200); assert(#writes==before,'Cleanup became persistent polling')
        """)

    def test_legacy_soft_target_cleanup_preserves_player_edits_and_retries_failed_writes(self):
        self.check("""
            ns.db.savedCVars={SoftTargetInteract='0',SoftTargetInteractRange='10',
                SoftTargetIconGameObject='0',unrelatedSetting='9'}
            cvars.SoftTargetInteract='2'; cvars.SoftTargetInteractRange='35'
            cvars.SoftTargetIconGameObject='1'; cvars.unrelatedSetting='1'
            local setter=C_CVar.SetCVar
            C_CVar.SetCVar=function() error('synthetic write failure') end
            ns.RestoreLegacySoftTargets(true)
            assert(cvars.SoftTargetInteract=='2' and cvars.SoftTargetInteractRange=='35')
            assert(ns.db.savedCVars.SoftTargetIconGameObject=='0','Failed restoration lost original')
            assert(cvars.unrelatedSetting=='1')
            C_CVar.SetCVar=setter; ns.RestoreLegacySoftTargets(true)
            assert(cvars.SoftTargetIconGameObject=='0' and ns.db.savedCVars==nil)
        """)

    def test_legacy_soft_target_cleanup_defers_until_combat_ends_even_with_loot_disabled(self):
        self.check("""
            ns.db.enabled=false; ns.db.savedCVars={SoftTargetInteract='0',SoftTargetNameplateInteract='0'}
            cvars.SoftTargetInteract='3'; cvars.SoftTargetNameplateInteract='1'
            combat=true; local before=#writes; Fire('PLAYER_LOGIN'); Tick(120)
            assert(#writes==before and ns.db.savedCVars)
            combat=false; Fire('PLAYER_REGEN_ENABLED')
            assert(cvars.SoftTargetInteract=='0' and cvars.SoftTargetNameplateInteract=='0')
            assert(ns.db.savedCVars==nil)
        """)

    def test_cleanup_final_pass_survives_disabling_builtin_sparkles(self):
        self.check("""
            ns.db.savedCVars={SoftTargetInteract='0'}; cvars.SoftTargetInteract='3'
            Fire('PLAYER_LOGIN')
            settings.enabled:Change(false)
            cvars.SoftTargetInteract='3'; Tick(110)
            assert(cvars.SoftTargetInteract=='0' and ns.db.savedCVars==nil)
            assert(cvars.outlineModeShowLootEffectWhenDisabled=='0')
            ns.db.savedCVars={SoftTargetInteract=false,SoftTargetInteractRange=math.huge,
                SoftTargetInteractArc={},SoftTargetIconGameObject='SECRET',unrelatedSetting='2'}
            issecretvalue=function(value) return value=='SECRET' end
            cvars.unrelatedSetting='1'; local before=#writes
            ns.RestoreLegacySoftTargets(true)
            assert(#writes==before and ns.db.savedCVars==nil)
            assert(cvars.unrelatedSetting=='1')
        """)

    def test_walton_pickups_wait_for_delivery_and_investigation_turnins(self):
        self.check("""
            UnitLevel=function() return 18 end
            UnitRace=function() return 'Undead','Scourge',5 end
            npcs[261366]={name='Walton',spawns={[12]={{22,30}}}}
            quests[95495]={name='The Hermit Tanner',finishedBy={{261366}}}
            quests[95621]={name='Trouble in the Valley',questLevel=18,requiredLevel=14,
                requiredRaces=8589934770,startedBy={{261366}},finishedBy={{261366}}}
            quests[95508]={name='Unwelcome Guests',questLevel=18,requiredLevel=14,
                requiredRaces=8589934770,startedBy={{261366}},finishedBy={{261366}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(id,wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted and mini==wanted,'Walton chain visibility wrong '..id)
            end
            Check(95621,false); Check(95508,false)
            active={95495}; done[95495]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(95495,true); Check(95621,false); Check(95508,false)
            completed[95495]=true; active={}; Fire('QUEST_TURNED_IN',95495); Tick(100)
            Check(95621,true); Check(95508,false)
            active={95621}; done[95621]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(95621,true); Check(95508,false)
            completed[95621]=true; active={}; Fire('QUEST_TURNED_IN',95621); Tick(100)
            Check(95621,false); Check(95508,true)
            completed={}; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            settings.filterAvailable:Change(false); Tick(100)
            Check(95621,true); Check(95508,true)
            settings.filterAvailable:Change(true); Tick(100)
            Check(95621,false); Check(95508,false)
            local player={active={},skills={},level=18,race=5,class=1,confirmed={[95621]=true,[95508]=true}}
            assert(not ns.test.Eligible(95621,player) and not ns.test.Eligible(95508,player))
        """)

    def test_foreverdb_level_corrections_are_guarded_and_used_by_both_maps(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            for id,row in pairs(ns.questFieldOverrides) do
                quests[id]={name='Observed quest '..id,questLevel=row.questLevel.was,startedBy={{10}}}
                assert(ns.GetQuestSummary(id).level==row.questLevel.value)
                assert(quests[id].questLevel==row.questLevel.was,'Provider row was mutated')
            end
            UnitLevel=function() return 15 end
            ns.db.showLowLevel=false; ns.db.levelsBelow=5
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Contains(id)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                return world and mini
            end
            assert(Contains(91732) and Contains(91723),'Updated level cutoff did not reach both maps')
            quests[91732].questLevel=6 -- A future provider changed its value again.
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(not Contains(91732),'Stale correction overrode a newer provider value')
            quests[91723].questLevel=-1
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(Contains(91723),'Scaling quest was assigned a fixed cutoff')
        """)

    def test_verified_character_mask_fallbacks_preserve_native_updates(self):
        self.check("""
            local cases={{96136,7,64},{93797,8,128},{98341,11,1024},{98404,11,1024},{98738,11,1024}}
            for _,case in ipairs(cases) do
                local id,wanted,mask=case[1],case[2],case[3]
                quests[id]={requiredClasses=0}
                for _,strict in ipairs({true,false}) do
                    ns.db.filterAvailable=strict
                    for _,confirmed in ipairs({true,false}) do
                        for _,class in ipairs({1,2,3,4,5,7,8,9,11}) do
                            local player={active={},skills={},level=60,race=96,class=class,confirmed={[id]=confirmed}}
                            assert(ns.test.Eligible(id,player)==(class==wanted),'Class fallback failed '..id..'/'..class)
                        end
                    end
                end
                assert(quests[id].requiredClasses==0,'Shared mask was mutated')
                quests[id].requiredClasses=4 -- Future native correction takes precedence.
                assert(ns.test.Eligible(id,{active={},skills={},level=60,race=96,class=3}))
                assert(not ns.test.Eligible(id,{active={},skills={},level=60,race=96,class=wanted}))
            end
            quests[8249]={requiredClasses=0,zoneOrSort=-162} -- Ravenholdt turn-in is open to all classes.
            assert(ns.test.Eligible(8249,{active={},skills={},level=60,race=96,class=3}))
        """)

    def test_compendium_race_fallback_preserves_forsaken_and_alliance_exclusions(self):
        self.check("""
            quests[1049]={requiredRaces=162,requiredLevel=28,questLevel=38}
            for _,strict in ipairs({true,false}) do
                ns.db.filterAvailable=strict
                for _,race in ipairs({1,2,3,4,5,6,7,8,95,96}) do
                    for _,class in ipairs({1,2,3,4,5,7,8,9,11}) do
                        local player={active={},skills={},level=38,race=race,class=class,confirmed={[1049]=true}}
                        local allowed=race==2 or race==6 or race==8 or race==96
                        assert(ns.test.Eligible(1049,player)==allowed,'Compendium mask failed '..race..'/'..class)
                    end
                end
            end
            assert(quests[1049].requiredRaces==162,'Shared race mask was mutated')
            quests[1049].requiredRaces=16 -- A later provider value must supersede the fallback.
            local player={active={},skills={},level=38,race=5,class=3}
            assert(ns.test.Eligible(1049,player)); player.race=96
            assert(not ns.test.Eligible(1049,player),'Stale fallback overrode new provider mask')
        """)

    def test_screenshot_pickups_respect_character_on_both_maps_and_ready_turnins(self):
        self.check("""
            npcs[259119]={name='Alaana Stormwalker',spawns={[12]={{22,30}}}}
            npcs[3978]={name='Sage Truthseeker',spawns={[12]={{22,30}}}}
            quests[96136]={name='Call of Air',requiredClasses=0,requiredRaces=8589934592,
                requiredLevel=30,questLevel=35,startedBy={{259119}},finishedBy={{259119}}}
            quests[1049]={name='Compendium of the Fallen',requiredRaces=162,requiredLevel=28,
                questLevel=38,startedBy={{3978}},finishedBy={{3978}}}
            UnitLevel=function() return 35 end
            UnitRace=function() return 'Skyborne','Skyborne',96 end
            UnitClass=function() return 'Hunter','HUNTER',3 end
            UnitFactionGroup=function() return 'Horde' end
            EnableMinimapMock(); ns.InitMinimap()
            local function Check(id,wanted)
                ns.RequestMap(nil,'FORCE_REFRESH'); Tick(120)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted and mini==wanted,'Character filter differs between maps '..id)
            end
            Check(96136,false); Check(1049,true)
            UnitClass=function() return 'Shaman','SHAMAN',7 end
            Check(96136,true)
            UnitRace=function() return 'Undead','Scourge',5 end
            Check(1049,false); Check(96136,false)
            active={1049}; done[1049]=true
            Check(1049,true) -- An already accepted ready turn-in remains visible.
        """)

    def test_native_prerequisite_expressions_replace_historical_fallbacks(self):
        self.check("""
            local player={active={},skills={},level=40,race=5,class=3,confirmed={[92459]=true}}
            quests[92459]={name='Friend of the Kirin Tor'}
            completed[96984]=true
            assert(not ns.test.Eligible(92459,player),'Missing native data lost legacy gate')
            quests[92459].preQuestSingle={92458,96984}
            assert(ns.test.Eligible(92459,player),'Legacy Alliance link overruled native Horde alternative')
            completed[96984]=nil; completed[92458]=true
            assert(ns.test.Eligible(92459,player),'Native Alliance alternative rejected')
            completed[92458]=nil; player.active[96984]=true; done[96984]=true
            assert(not ns.test.Eligible(92459,player),'Active alternative counted as turned in')
            quests[545]={preQuestGroup={544,93680}}
            completed[544]=true
            assert(not ns.test.Eligible(545,player),'Native AND list lost key requirement')
            completed[93680]=true
            assert(ns.test.Eligible(545,player),'Complete native AND list rejected')
            quests[92434]={preQuestSingle={545}}; completed[545]=true; completed[93680]=nil
            assert(ns.test.Eligible(92434,player),'Stale redundant key gate overrode native predecessor')
            assert(quests[92459].preQuestSingle[2]==96984 and quests[545].preQuestGroup[2]==93680)
        """)

    def test_feralas_incursion_missions_hidden_on_both_maps_even_after_npc_offer(self):
        self.check("""
            UnitLevel=function() return 60 end
            npcs[10]={name='Field Captain Arunnel',spawns={[12]={{22,30}}}}
            local missions={81855,81856,81857,81858,81859,81860,81861,81863,81864,
                81865,81866,81867,81868,81870,81871,81872,81873,81874}
            for _,id in ipairs(missions) do
                quests[id]={name='Feralas Mission '..id,questLevel=52,requiredLevel=47,
                    startedBy={{10}},finishedBy={{10}}}
                assert(ns.pickupPolicy.sod[id],'Missing screenshot mission policy '..id)
            end
            quests[900001]={name='Ordinary Forever quest',startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local function Check(wanted)
                local world,mini={},{}
                for _,pin in ipairs(WorldMapFrame.pins) do for id in pairs(pin.quests) do world[id]=true end end
                for _,pin in pairs(ns.testMinimapActive) do for id in pairs(pin.data.quests) do mini[id]=true end end
                for _,id in ipairs(missions) do
                    assert((world[id] or false)==wanted and (mini[id] or false)==wanted,'Incursion leak '..id)
                end
                assert(world[900001] and mini[900001],'Ordinary quest hidden with seasonal content')
            end
            Check(false)
            UnitGUID=function() return 'Creature-0-1-0-0-10-000001' end
            C_GossipInfo={GetAvailableQuests=function()
                local rows={{questID=900001}}
                for _,id in ipairs(missions) do rows[#rows+1]={questID=id} end
                return rows
            end}
            Fire('GOSSIP_SHOW'); Tick(120); Check(false)
            ns.db.filterAvailable=false; ns.RequestMap(); Tick(120); Check(true)
            assert(ns.GetQuestSummary(81855).classification=='Season of Discovery')
            ns.db.filterAvailable=true; active={81855}; done[81855]=true
            Fire('QUEST_LOG_UPDATE'); Tick(120)
            local found=false
            for _,pin in ipairs(WorldMapFrame.pins) do
                if pin.quests[81855] then found=pin.quests[81855].kind=='turnin' end
            end
            assert(found,'Actual ready turn-in was lost')
        """)

    def test_all_generated_unsupported_seasons_block_confirmed_offers(self):
        self.check("""
            local count=0
            local player={level=60,race=5,class=1,active={},skills={},confirmed={}}
            for id in pairs(ns.pickupPolicy.sod) do
                count=count+1; quests[id]={requiredLevel=1}
                player.confirmed[id]=true
                assert(not ns.test.Eligible(id,player),'Generated unsupported season offer leaked '..id)
            end
            assert(count>=68)
            for _,id in ipairs({76156,76160,76240,98251,98252,2849,2856}) do
                assert(not ns.pickupPolicy.sod[id],'Reused/ordinary quest was classified by season membership')
            end
        """)

    def test_wild_leather_sod_duplicate_hidden_and_normal_profession_chain_preserved(self):
        self.check("""
            UnitLevel=function() return 50 end
            UnitRace=function() return 'Undead','Scourge',5 end
            UnitFactionGroup=function() return 'Horde' end
            npcs[7854]={name='Jangdor Swiftstrider',spawns={[12]={{22,30}}}}
            quests[2854]={name='Wild Leather Armor',requiredRaces=16}
            quests[2856]={name='Wild Leather Vest',requiredRaces=16,preQuestSingle={2854},
                requiredSkill={165,225},startedBy={{7854}},finishedBy={{7854}}}
            quests[82656]={name='Wild Leather Vest',requiredRaces=16,startedBy={{7854}},finishedBy={{7854}}}
            quests[82657]={name='Wild Leather Vest',requiredRaces=1,startedBy={{7854}}}
            local rank=224
            C_SkillInfo={GetNumSkillLines=function() return 1 end,
                GetSkillLineInfo=function() return {skillID=165,rank=rank} end}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(120)
            local function Check(normal,duplicate)
                local seen,mini={},{}
                for _,pin in ipairs(WorldMapFrame.pins) do
                    for id in pairs(pin.quests) do seen[id]=true end
                end
                for _,pin in pairs(ns.testMinimapActive) do
                    for id in pairs(pin.data.quests) do mini[id]=true end
                end
                assert((seen[2856] or false)==normal and (mini[2856] or false)==normal)
                assert((seen[82656] or false)==duplicate and (mini[82656] or false)==duplicate)
                assert(not seen[82657] and not mini[82657],'Wrong-faction duplicate leaked')
            end
            Check(false,false)
            completed[2854]=true; Fire('QUEST_TURNED_IN',2854); Tick(120); Check(false,false)
            rank=225; Fire('SKILL_LINES_CHANGED'); Tick(120); Check(true,false)
            local player={level=50,race=5,class=3,active={},skills={[165]=225},confirmed={[82656]=true}}
            assert(not ns.test.Eligible(82656,player),'Confirmed observation restored SoD duplicate')
            ns.db.filterAvailable=false; ns.RequestMap(); Tick(120); Check(true,true)
            assert(ns.GetQuestSummary(82656).classification:find('Season of Discovery',1,true))
            ns.db.filterAvailable=true; active={82656}; done[82656]=true
            Fire('QUEST_LOG_UPDATE'); Tick(120); Check(true,true)
        """)

    def test_sod_pvp_and_rekindle_quests_remain_season_restricted(self):
        self.check("""
            local player={active={},skills={},level=60,race=5,class=3,confirmed={}}
            for _,id in ipairs({79090,79098,80001}) do
                quests[id]={questLevel=25}
                player.confirmed[id]=true
                assert(not ns.test.Eligible(id,player),'SoD event restored by stale offer')
                ns.db.filterAvailable=false
                assert(ns.test.Eligible(id,player),'Broad view cannot browse labeled SoD quest')
                ns.db.filterAvailable=true
                player.confirmed[id]=nil
            end
        """)

    def test_missing_minimum_level_falls_back_without_overruling_server_offers(self):
        self.check("""
            quests[1]={questLevel=30,requiredLevel=0}
            quests[2]={questLevel=30,requiredLevel=20}
            quests[3]={questLevel=-1,requiredLevel=0}
            local player={active={},skills={},level=22,race=5,class=3}
            assert(not ns.test.Eligible(1,player),'Unknown minimum allowed a future quest')
            assert(ns.test.Eligible(2,player),'Known lower pickup level was overwritten')
            assert(ns.test.Eligible(3,player),'Scaling level became a fixed minimum')
            ns.db.showLowLevel=true
            assert(not ns.test.Eligible(1,player),'Low-level toggle bypassed minimum')
            player.confirmed={[1]=true}
            assert(ns.test.Eligible(1,player),'Actual server offer lost precedence')
            player.confirmed=nil; player.level=30
            assert(ns.test.Eligible(1,player),'Fallback did not unlock at quest level')
            player.level=22; ns.db.filterAvailable=false
            assert(ns.test.Eligible(1,player),'Broad browsing unexpectedly restricted')
        """)

    def test_missing_sulhasa_location_uses_fallback_until_provider_has_spawns(self):
        self.check("""
            UnitFactionGroup=function() return 'Horde' end
            UnitRace=function() return 'Undead','Scourge',5 end
            npcs[14242]={name='Sulhasa',friendlyToFaction='H'}
            quests[98093]={name='Field to Clear',requiredRaces=8589934770,
                startedBy={{14242}},finishedBy={{14242}}}
            LibQuestieDB.Support.Get=function()
                return {private={areaIdToUiMapId={[17]=1413,[12]=1429}}}
            end
            assert(ns.InitDatabase())
            WorldMapFrame.mapID=1413
            EnableMinimapMock(); miniMapID=1413; miniPX=.48; miniPY=.775
            ns.InitMinimap(); ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[98093])
            assert(WorldMapFrame.pins[1].x==.48 and WorldMapFrame.pins[1].y==.775)
            assert(next(ns.testMinimapActive),'Missing NPC fallback did not reach minimap')
            assert(npcs[14242].spawns==nil,'Shared NPC data was mutated')
            C_Map.GetMapInfo=function(id)
                if id==1414 then return {mapType=2,name='Kalimdor'} end
                return {mapType=3,parentMapID=1414,name='The Barrens'}
            end
            C_Map.GetMapRectOnMap=function() return .1,.9,.2,.8 end
            WorldMapFrame.mapID=1414; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(#WorldMapFrame.pins==1 and math.abs(WorldMapFrame.pins[1].x-.484)<.00001,
                'Observed fallback did not project to continent map')
            WorldMapFrame.mapID=1413
            active={98093}; done[98093]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            assert(WorldMapFrame.pins[1].quests[98093].kind=='turnin')
            npcs[14242].spawns={[17]={{49,78}}}
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].x==.49,'Fallback duplicated newer native spawn')
        """)

    def test_library_ready_turnins_route_to_character_capital_without_new_pickups(self):
        self.check("""
            npcs[211022]={name='Owen Thadd',friendlyToFaction='H',spawns={[12]={{22,30}}}}
            npcs[211033]={name='Garion Wendell',friendlyToFaction='A',spawns={[12]={{70,70}}}}
            quests[78127]={name='The Dalaran Digest',finishedBy={{211033}},startedBy={{211033}}}
            active={78127}; done[78127]=true
            UnitRace=function() return 'Undead','Scourge',5 end
            UnitFactionGroup=function() return 'Horde' end
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[78127].label=='Owen Thadd')
            assert(next(ns.testMinimapActive),'Horde library turn-in absent on minimap')
            assert(quests[78127].finishedBy[1][1]==211033,'Provider giver list was mutated')
            UnitRace=function() return 'Human','Human',1 end
            UnitFactionGroup=function() return 'Alliance' end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[78127].label=='Garion Wendell')
            active={}; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(#WorldMapFrame.pins==0,'Turn-in correction restored hidden collection pickups')
        """)

    def test_world_map_combat_defers_cold_warm_and_zone_refreshes_but_minimap_runs(self):
        self.check("""
            local acquire,remove,removeAll=WorldMapFrame.AcquirePin,WorldMapFrame.RemovePin,WorldMapFrame.RemoveAllPinsByTemplate
            local acquired=0
            WorldMapFrame.AcquirePin=function(self,...)
                assert(not combat,'Protected map acquisition during combat')
                acquired=acquired+1; return acquire(self,...)
            end
            WorldMapFrame.RemovePin=function(self,...)
                assert(not combat,'Map release during combat'); return remove(self,...)
            end
            WorldMapFrame.RemoveAllPinsByTemplate=function(self,...)
                assert(not combat,'Map clear during combat'); return removeAll(self,...)
            end
            npcs[10]={name='First zone giver',spawns={[12]={{22,30}}}}
            npcs[11]={name='Other zone giver',spawns={[14]={{40,50}}}}
            quests[1]={startedBy={{10}}}; quests[2]={startedBy={{11}}}
            EnableMinimapMock(); ns.InitMinimap()
            combat=true; Fire('PLAYER_REGEN_DISABLED'); ns.RequestMap(); Tick(150)
            assert(acquired==0 and #WorldMapFrame.pins==0)
            assert(next(ns.testMinimapActive),'Combat gate incorrectly stopped plain minimap frames')
            combat=false; Fire('PLAYER_REGEN_ENABLED'); Tick(100)
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[1])
            local before=acquired
            combat=true; Fire('PLAYER_REGEN_DISABLED')
            assert(not WorldMapFrame.pins[1]:IsShown())
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            WorldMapFrame:Show(); WorldMapFrame.provider:OnShow(); Tick(20)
            assert(acquired==before,'Warm cache acquired pins during combat')
            WorldMapFrame.mapID=1412; ns.RequestMap(); Fire('QUEST_LOG_UPDATE'); Tick(100)
            assert(acquired==before)
            combat=false; Fire('PLAYER_REGEN_ENABLED'); Tick(100)
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[2])
        """)

    def test_combat_cancels_running_map_scan_and_hidden_map_resumes_safely(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            local original=ns.BuildMap; local finishes=0
            ns.BuildMap=function(...)
                coroutine.yield(); finishes=finishes+1; return original(...)
            end
            ns.RequestMap(); Tick(1)
            combat=true; Tick(10)
            assert(finishes==0 and #WorldMapFrame.pins==0,'Worker completed map publication in combat')
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            combat=false; Fire('PLAYER_REGEN_ENABLED'); Tick(10)
            assert(#WorldMapFrame.pins==0)
            WorldMapFrame:Show(); WorldMapFrame.provider:OnShow(); Tick(100)
            assert(finishes==1 and #WorldMapFrame.pins==1,'Map failed to rebuild after combat')
        """)

    def test_taint_report_only_reads_ownership_and_handles_unavailable_api(self):
        self.check("""
            SlashCmdList.QUESTLITE('taint')
            assert(messages[#messages]:find('unavailable',1,true))
            local handler=function() end; ActionButton_UpdateCooldown=handler
            MultiBarBottomRightButton2={OnEvent=handler}
            local calls=0
            issecurevariable=function(object,key)
                calls=calls+1
                if object=='ActionButton_UpdateCooldown' then return false,'ExampleAddon' end
                return true
            end
            local before=#writes
            SlashCmdList.QUESTLITE('taint')
            assert(calls>5 and #writes==before)
            assert(ActionButton_UpdateCooldown==handler and MultiBarBottomRightButton2.OnEvent==handler)
            local found=false
            for _,message in ipairs(messages) do if message:find('tainted by ExampleAddon',1,true) then found=true end end
            assert(found,'Tainted owner missing from diagnostic output')
        """)

    def test_goblin_lockpicks_is_rogue_only_on_both_maps_and_confirmed_offers(self):
        self.check("""
            UnitLevel=function() return 23 end
            UnitClass=function() return 'Hunter','HUNTER',3 end
            npcs[4086]={name='Veenix',spawns={[12]={{22,30}}}}
            quests[78270]={name='Goblin Lockpicks',questLevel=23,requiredClasses=0,
                startedBy={{4086}},finishedBy={{4086}}}
            quests[1]={name='Ordinary pickup',startedBy={{4086}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(wanted)
                local world=WorldMapFrame.pins[1]
                local mini=select(2,next(ns.testMinimapActive))
                assert(world and mini and world.quests[1] and mini.data.quests[1])
                assert((world.quests[78270]~=nil)==wanted and (mini.data.quests[78270]~=nil)==wanted)
            end
            Check(false)
            settings.filterAvailable:Change(false); Tick(100); Check(false)
            settings.filterAvailable:Change(true); Tick(100)
            UnitClass=function() return 'Rogue','ROGUE',4 end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100); Check(true)
            WorldMapFrame.pins[1]:OnMouseEnter()
            assert(table.concat(QuestLiteTooltip.lines,' '):find('Rogue',1,true))
            for _,class in ipairs({1,2,3,5,7,8,9,11}) do
                local player={active={},skills={},level=23,race=5,class=class,confirmed={[78270]=true}}
                assert(not ns.test.Eligible(78270,player),'Wrong-class confirmed offer restored Rogue quest')
            end
            for _,race in ipairs({1,5,95,96}) do
                local player={active={},skills={},level=23,race=race,class=4}
                assert(ns.test.Eligible(78270,player),'Invented faction/chain restriction blocked Rogue')
            end
            assert(quests[78270].requiredClasses==0,'Shared provider mask was mutated')
        """)

    def test_dalaran_entry_waits_for_both_key_and_patrol_turnins_on_both_maps(self):
        self.check("""
            UnitLevel=function() return 34 end
            UnitRace=function() return 'Skyborne','Skyborne',96 end
            UnitClass=function() return 'Hunter','HUNTER',3 end
            UnitFactionGroup=function() return 'Horde' end
            npcs[2410]={name='Magus Wordeen Voidglare',spawns={[12]={{22,30}}}}
            for _,id in ipairs({544,93680,545,92434}) do
                quests[id]={name='Attunement step '..id,questLevel=34,requiredLevel=30,
                    requiredRaces=8589934770,startedBy={{2410}},finishedBy={{2410}}}
            end
            quests[545].preQuestSingle={544}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(id,wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted and mini==wanted,'Dalaran visibility wrong '..id)
            end
            Check(545,false); Check(92434,false)
            active={544,93680}; done[544]=true; done[93680]=true
            Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(544,true); Check(93680,true); Check(545,false); Check(92434,false)
            completed[544]=true; active={93680}; Fire('QUEST_TURNED_IN',544); Tick(100)
            Check(545,false); Check(92434,false)
            completed[93680]=true; active={}; Fire('QUEST_TURNED_IN',93680); Tick(100)
            Check(545,true); Check(92434,false)
            active={545}; done[545]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(545,true); Check(92434,false)
            completed[545]=true; active={}; Fire('QUEST_TURNED_IN',545); Tick(100)
            Check(92434,true) -- No Bel'varil quest has been completed.
            local player={active={},skills={},level=34,race=96,class=3,confirmed={[545]=true,[92434]=true}}
            completed[93680]=nil
            assert(not ns.test.Eligible(545,player) and not ns.test.Eligible(92434,player),
                'Confirmed offers bypassed missing key turn-in')
            completed[93680]=true; completed[545]=nil
            player.active[545]=true
            assert(not ns.test.Eligible(92434,player),'Objectives bypassed Patrols turn-in')
            player.active={}; completed[545]=true
            C_Item={GetItemCount=function() return 0 end}
            assert(ns.test.Eligible(92434,player),'Provided Grimy Key became an inventory gate')
            ns.db.filterAvailable=false; completed={}
            assert(ns.test.Eligible(92434,player),'Broad browsing no longer permits locked quests')
            ns.db.filterAvailable=true; player.race=95
            assert(not ns.test.Eligible(92434,player),'Horde entry leaked to Alliance Skyborne')
        """)

    def test_toc_and_xml(self):
        for line in (ROOT / 'QuestLite/QuestLite.toc').read_text().splitlines():
            if line and not line.startswith('#'):
                self.assertTrue((ROOT / 'QuestLite' / line).is_file(), line)
        ET.parse(ROOT / 'QuestLite/Pins.xml')

    def test_blocked_action_recorder_filters_addons_bounds_history_and_prints_once(self):
        self.check("""
            local initial=#messages
            debugstack=function() return string.rep('trace ',400) end
            Fire('ADDON_ACTION_BLOCKED','OtherAddon','OtherAction()')
            assert(ns.db.blockedActions==nil and #messages==initial)
            for index=1,25 do Fire('ADDON_ACTION_BLOCKED','QuestLite','Action'..index..'()') end
            assert(#ns.db.blockedActions==10 and #messages==initial+1)
            assert(ns.db.blockedActions[1].action=='Action16()')
            assert(ns.db.blockedActions[10].action=='Action25()')
            assert(#ns.db.blockedActions[10].stack==1500)
            combat=true; Fire('ADDON_ACTION_FORBIDDEN','QuestLite','ProtectedAction()'); combat=false
            assert(ns.db.blockedActions[10].combat and ns.db.blockedActions[10].event=='ADDON_ACTION_FORBIDDEN')
            SlashCmdList.QUESTLITE('errors')
            assert(messages[#messages]:find('ProtectedAction()',1,true))
            SlashCmdList.QUESTLITE('errors clear')
            assert(ns.db.blockedActions==nil)
        """)

    def test_blocked_action_context_records_cvar_call_without_changing_pcall_behavior(self):
        self.check("""
            ns.currentAction='outer context'
            local setter=C_CVar.SetCVar
            C_CVar.SetCVar=function(name,value)
                Fire('ADDON_ACTION_BLOCKED','QuestLite','C_UnitAuras.GetAuraDataByIndex()')
                return setter(name,value)
            end
            cvars.outlineModeShowLootEffectWhenDisabled='0'
            Fire('CVAR_UPDATE','outlineModeShowLootEffectWhenDisabled'); Tick(100)
            local rows=ns.db.blockedActions
            assert(rows and rows[#rows].context=='SetCVar outlineModeShowLootEffectWhenDisabled')
            assert(cvars.outlineModeShowLootEffectWhenDisabled=='1' and ns.currentAction=='outer context')
            local ok,err=ns.TryAction('test error',function() error('original failure') end)
            assert(not ok and err:find('original failure',1,true) and ns.currentAction=='outer context')
        """)

    def test_blocked_action_history_handles_corruption_and_secret_event_fields(self):
        self.check("""
            ns.db.blockedActions='damaged'
            SlashCmdList.QUESTLITE('errors'); assert(#ns.db.blockedActions==0)
            ns.db.blockedActions={{invalid=true},{event='ADDON_ACTION_BLOCKED',action='SavedAction()'}}
            SlashCmdList.QUESTLITE('errors'); assert(#ns.db.blockedActions==1)
            issecretvalue=function(value) return value=='SECRET' end
            Fire('ADDON_ACTION_BLOCKED','SECRET','SecretAction()')
            assert(#ns.db.blockedActions==1)
            Fire('ADDON_ACTION_BLOCKED','QuestLite','SECRET')
            assert(ns.db.blockedActions[2].action=='Unavailable')
        """)

    def test_drop_rate_source_precedence_missing_rows_and_formatting(self):
        self.check("""
            local d=ns.testDropChances
            assert(d.Rate(100,10)==40) -- explicit manual correction
            assert(d.Rate(100,11)==60) -- quest-only server data ahead of crowdsourcing
            assert(d.Rate(100,12)==.01) -- crowd data fallback
            assert(d.Rate(101,10)==75) -- correction references crowd source
            assert(d.Rate(102,10)==35) -- missing server reference falls back to crowd
            assert(d.Rate(103,10)==90)
            assert(d.Rate(104,10)==0) -- zero is known, not missing
            assert(d.Rate(101,11)==nil and d.Rate(999,10)==nil)
            assert(d.FormatRate(.01)=='<0.1%' and d.FormatRate(0)=='0%')
            assert(d.FormatRate(12.345)=='12.3%' and d.FormatRate(nil)=='Unknown')
        """)

    def test_drop_rate_data_is_not_executed_and_invalid_values_are_unknown(self):
        self.check("""
            mockDropData.wowheadData="return {[200]={[10]=25},[201]={[10]=100}}; error('executed support data')"
            mockDropData.cmangosData={[200]={[10]=101,[11]=math.huge,[12]=-1,[13]=0/0}}
            mockDropFixes.Era={[200]={[10]=-99,[11]=101}}
        """)
        self.lua.execute((ROOT / 'QuestLite/DropChances.lua').read_text(), 'QuestLite', self.ns)
        self.check("""
            ns.InitDropChances()
            local d=ns.testDropChances
            assert(d.Rate(200,10)==25 and d.Rate(201,10)==100)
            for _,npc in ipairs({11,12,13,999}) do assert(d.Rate(200,npc)==nil) end
        """)

    def test_drop_item_and_unit_tooltips_active_items_only_and_no_duplicates(self):
        self.check("""
            quests[1]={objectives={[3]={{100},{101},{104}}},requiredSourceItems={102}}
            active[1]=1; Fire('QUEST_LOG_UPDATE')
            items[100]={name='Quest tooth',npcDrops={10,11,12}}
            items[101]={name='Quest bone',npcDrops={10}}
            items[102]={name='Quest source',npcDrops={10}}
            items[104]={name='Known zero',npcDrops={10}}
            npcs[10]={name='Wolf'}; npcs[11]={name='Bear'}; npcs[12]={name='Boar'}
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE')
            ns.testDropChances.ItemTooltip(tip,{id=100})
            assert(#tip.lines==4 and tip.lines[2]=='Wolf  40%')
            assert(tip.lines[3]=='Bear  60%' and tip.lines[4]=='Boar  <0.1%')
            ns.testDropChances.ItemTooltip(tip,{id=100}); assert(#tip.lines==4)
            tip:SetOwner(UIParent,'ANCHOR_NONE')
            AddNativeTooltipLine(tip,'Quest tooth') -- Quest title, not an objective.
            AddNativeTooltipLine(tip,'|cff8888885/5 Quest tooth|r')
            AddNativeTooltipLine(tip,'5/5 Quest tooth') -- Second party member.
            AddNativeTooltipLine(tip,'Quest bone: 0/1')
            AddNativeTooltipLine(tip,'0/1 Quest source')
            AddNativeTooltipLine(tip,'0/1 Known zero')
            ns.testDropChances.UnitTooltip(tip,{guid='Creature-0-1-0-0-10-000001'})
            assert(#tip.lines==6 and tip.lines[1]=='Quest tooth')
            assert(tip.lines[2]=='|cff8888885/5 Quest tooth (40%)|r')
            assert(tip.lines[3]=='5/5 Quest tooth (40%)')
            assert(tip.lines[4]=='Quest bone (75%): 0/1')
            assert(tip.lines[6]=='0/1 Known zero (0%)')
            ns.testDropChances.UnitTooltip(tip,{guid='Creature-0-1-0-0-10-000001'})
            assert(#tip.lines==6 and tip.lines[3]=='5/5 Quest tooth (40%)')
            tip:SetOwner(UIParent,'ANCHOR_NONE')
            ns.testDropChances.ItemTooltip(tip,{id=999}); assert(#tip.lines==0)
            ns.db.dropChances=false
            ns.testDropChances.ItemTooltip(tip,{id=100}); assert(#tip.lines==0)
            ns.db.dropChances=true
            active={}; Fire('QUEST_LOG_UPDATE')
            ns.testDropChances.ItemTooltip(tip,{id=100}); assert(#tip.lines==0)
        """)

    def test_drop_rates_unknowns_limits_and_restricted_tooltips(self):
        self.check("""
            quests[1]={objectives={[3]={{999}}}}; active[1]=1; Fire('QUEST_LOG_UPDATE')
            items[999]={name='Custom item',npcDrops={10}}
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE')
            AddNativeTooltipLine(tip,'Custom item')
            AddNativeTooltipLine(tip,'Soulbound')
            AddNativeTooltipLine(tip,'Unique')
            local shown=0; tip.Show=function() shown=shown+1 end
            ns.testDropChances.ItemTooltip(tip,{id=999})
            ns.testDropChances.ItemTooltip(tip,{id=999})
            assert(table.concat(tip.lines,'|')=='Custom item|Soulbound|Unique')
            assert(shown==0 and tip.QuestLiteDropToken==nil,'Unknown rate mutated tooltip state')
            items[999].npcDrops={}
            ns.testDropChances.ItemTooltip(tip,{id=999})
            assert(#tip.lines==3 and shown==0,'Object-only item gained an empty section')
            tip:SetOwner(UIParent,'ANCHOR_NONE')
            AddNativeTooltipLine(tip,'0/1 Custom item')
            ns.testDropChances.UnitTooltip(tip,{guid='Creature-0-1-0-0-10-000001'})
            assert(#tip.lines==1 and tip.lines[1]=='0/1 Custom item')
            tip:SetOwner(UIParent,'ANCHOR_NONE')
            local secret=setmetatable({},{__index=function() error('Read restricted tooltip data') end})
            issecretvalue=function(value) return value==secret or value=='SECRET' end
            ns.testDropChances.ItemTooltip(tip,secret)
            ns.testDropChances.ItemTooltip(tip,{id='SECRET'})
            ns.testDropChances.UnitTooltip(tip,{guid='SECRET'})
            IsInInstance=function() return true end
            ns.testDropChances.UnitTooltip(tip,setmetatable({},{__index=function() error('Read instance GUID') end}))
            assert(#tip.lines==0)
        """)

    def test_drop_rates_register_native_tooltip_pipeline(self):
        self.check("""
            nativeDropCallbacks={}
            GameTooltip=CreateFrame('GameTooltip'); ItemRefTooltip=CreateFrame('GameTooltip')
            GameTooltip.GetPrimaryTooltipData=function() end
            TooltipDataProcessor={AddTooltipPostCall=function(kind,callback) nativeDropCallbacks[kind]=callback end}
            Enum={TooltipDataType={Item=1,Unit=2}}
        """)
        self.lua.execute((ROOT / 'QuestLite/DropChances.lua').read_text(), 'QuestLite', self.ns)
        self.check("""
            ns.InitDropChances()
            assert(nativeDropCallbacks[1] and nativeDropCallbacks[2])
            quests[1]={objectives={[3]={{100}}}}; active[1]=1; Fire('QUEST_LOG_UPDATE')
            items[100]={name='Tooth',npcDrops={10}}
            GameTooltip:SetOwner(UIParent,'ANCHOR_NONE')
            AddNativeTooltipLine(GameTooltip,'0/1 Tooth')
            GameTooltip.GetName=function() return 'NativeDropTest' end
            NativeDropTestTextLeft1=GameTooltip.TextLeft1
            nativeDropCallbacks[2](GameTooltip,{guid='Creature-0-1-0-0-10-000001'})
            assert(#GameTooltip.lines==1 and GameTooltip.lines[1]=='0/1 Tooth (40%)')
            ItemRefTooltip:SetOwner(UIParent,'ANCHOR_NONE')
            nativeDropCallbacks[1](ItemRefTooltip,{id=100})
            assert(#ItemRefTooltip.lines==2)
            local other=CreateFrame('GameTooltip'); other:SetOwner(UIParent,'ANCHOR_NONE')
            nativeDropCallbacks[1](other,{id=100}); assert(#other.lines==0)
        """)

    def test_drop_rates_register_legacy_tooltip_scripts(self):
        self.check("""
            GameTooltip=CreateFrame('GameTooltip'); ItemRefTooltip=CreateFrame('GameTooltip')
            for _,tip in ipairs({GameTooltip,ItemRefTooltip}) do
                tip.hooks={}
                tip.HasScript=function() return true end
                tip.HookScript=function(self,name,callback) self.hooks[name]=callback end
                tip.GetItem=function() return 'Tooth','item:100:0:0:0' end
                tip.GetUnit=function() return 'Wolf','mouseover' end
            end
            UnitGUID=function() return 'Creature-0-1-0-0-10-000001' end
        """)
        self.lua.execute((ROOT / 'QuestLite/DropChances.lua').read_text(), 'QuestLite', self.ns)
        self.check("""
            ns.InitDropChances()
            quests[1]={objectives={[3]={{100}}}}; active[1]=1; Fire('QUEST_LOG_UPDATE')
            items[100]={name='Tooth',npcDrops={10}}
            npcs[10]={name='Wolf'}
            GameTooltip:SetOwner(UIParent,'ANCHOR_NONE')
            AddNativeTooltipLine(GameTooltip,'0/1 Tooth')
            GameTooltip.hooks.OnTooltipSetUnit(GameTooltip)
            assert(#GameTooltip.lines==1 and GameTooltip.lines[1]=='0/1 Tooth (40%)')
            GameTooltip.hooks.OnTooltipCleared(GameTooltip)
            assert(GameTooltip.QuestLiteDropToken==nil)
            GameTooltip:SetOwner(UIParent,'ANCHOR_NONE')
            GameTooltip.hooks.OnTooltipSetItem(GameTooltip)
            assert(GameTooltip.lines[2]=='Wolf  40%')
        """)

    def test_pin_template_is_self_contained_on_forever(self):
        frame = ET.parse(ROOT / 'QuestLite/Pins.xml').getroot()[0]
        self.assertEqual(frame.tag.rsplit('}', 1)[-1], 'Frame')
        self.assertNotIn('inherits', frame.attrib,
                         'Forever has MapCanvasPinMixin but no MapCanvasPinTemplate XML node')
        self.assertEqual(frame.attrib['mixin'], 'QuestLitePinMixin')
        self.assertEqual(frame.attrib['enableMouse'], 'true')
        self.assertEqual(frame.attrib['virtual'], 'true')
        self.assertTrue(self.lua.eval('type(QuestLitePinMixin.OnAcquired)=="function"'))

    def test_settings_and_cvar_restoration(self):
        self.check("""
            assert(ns.db.sparkleOther==nil and ns.db.sparkleQuest==nil)
            assert(cvars.SoftTargetInteract=='0')
            assert(cvars.outlineModeShowLootEffectWhenDisabled=='1')
            SlashCmdList.QUESTLITE('off')
            assert(cvars.SoftTargetInteract=='0')
            assert(cvars.SoftTargetInteractRange=='10')
            assert(cvars.outlineModeShowLootEffectWhenDisabled=='0')
            assert(ns.db.savedCVars==nil)
        """)

    def test_combat_shutdown_defers_writes(self):
        self.check("""
            Fire('PLAYER_REGEN_DISABLED'); combat=true
            local count=#writes
            SlashCmdList.QUESTLITE('off'); Tick(20)
            assert(#writes==count)
            combat=false; Fire('PLAYER_REGEN_ENABLED')
            assert(cvars.SoftTargetInteract=='0')
            assert(cvars.outlineModeShowLootEffectWhenDisabled=='0')
        """)

    def test_eligibility(self):
        self.check("""
            local p={active={},skills={},level=10,race=1,class=1}
            quests[1]={requiredLevel=11}; assert(not ns.test.Eligible(1,p))
            quests[1]={requiredRaces=2}; assert(not ns.test.Eligible(1,p))
            quests[1]={requiredClasses=2}; assert(not ns.test.Eligible(1,p))
            quests[1]={preQuestSingle={2,3}}; assert(not ns.test.Eligible(1,p))
            completed[3]=true; assert(ns.test.Eligible(1,p))
            quests[1]={preQuestGroup={2,3}}; assert(not ns.test.Eligible(1,p))
            completed[2]=true; assert(ns.test.Eligible(1,p))
            quests[1]={preQuestGroup={-4}}; assert(not ns.test.Eligible(1,p))
            p.active[4]=true; assert(not ns.test.Eligible(1,p))
            completed[4]=true; assert(ns.test.Eligible(1,p))
            quests[1]={preQuestGroup={5}}; quests[5]={exclusiveTo={4}}
            assert(ns.test.Eligible(1,p))
            quests[1]={preQuestSingle={3},preQuestGroup={99}}; assert(ns.test.Eligible(1,p))
            quests[1]={inGroupWith={4}}; assert(ns.test.Eligible(1,p))
            quests[1]={requiredSpell=-100}; assert(ns.test.Eligible(1,p))
            quests[1]={requiredSpell=100}; assert(not ns.test.Eligible(1,p))
            quests[1]={requiredSkill={164,50}}; assert(not ns.test.Eligible(1,p))
            p.skills[164]=50; assert(ns.test.Eligible(1,p))
            quests[1]={parentQuest=4}; assert(ns.test.Eligible(1,p))
            quests[1]={exclusiveTo={4}}; assert(not ns.test.Eligible(1,p))
            quests[1]={requiredMaxLevel=9}; assert(not ns.test.Eligible(1,p))
            quests[1]={}; completed[1]=true; assert(not ns.test.Eligible(1,p))
        """)

    def test_confirmed_offer_cannot_skip_required_chain_steps(self):
        self.check("""
            local p={active={},confirmed={[900002]=true},skills={},skillsKnown=true,level=22,race=5,class=2}
            quests[900002]={preQuestSingle={900001}}
            assert(not ns.test.Eligible(900002,p),'NPC offer bypassed an unfinished prerequisite')
            p.active[900001]=true
            assert(not ns.test.Eligible(900002,p),'Accepting a prerequisite was treated as turning it in')
            done[900001]=true
            assert(not ns.test.Eligible(900002,p),'Completing objectives was treated as turning in the prerequisite')
            completed[900001]=true; p.active[900001]=nil
            assert(ns.test.Eligible(900002,p))
            quests[900002]={preQuestGroup={900001,900003}}
            assert(not ns.test.Eligible(900002,p),'Grouped prerequisite was bypassed')
            completed[900003]=true; assert(ns.test.Eligible(900002,p))
            quests[900002]={parentQuest=900004}
            assert(not ns.test.Eligible(900002,p))
            p.active[900004]=true; assert(ns.test.Eligible(900002,p))
            quests[900002]={availableStartingWith=900005}
            assert(not ns.test.Eligible(900002,p))
            p.active[900005]=true; assert(ns.test.Eligible(900002,p))
        """)

    def test_chain_unlocks_on_turnin_on_world_map_and_minimap(self):
        self.check("""
            npcs[10]={name='Chain giver',spawns={[12]={{22,30}}}}
            quests[900001]={name='Step one',startedBy={{10}}}
            quests[900002]={name='Step two',preQuestSingle={900001},startedBy={{10}},finishedBy={{10}}}
            quests[900003]={name='Step three',preQuestSingle={900002},startedBy={{10}}}
            UnitGUID=function() return 'Creature-0-1-0-0-10-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=900001},{questID=900002},{questID=900003}} end}
            EnableMinimapMock(); ns.InitMinimap(); Fire('GOSSIP_SHOW'); Tick(100)
            local function CheckPresent(id, expected)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==expected and mini==expected,'Wrong chain visibility for '..id)
            end
            CheckPresent(900001,true); CheckPresent(900002,false); CheckPresent(900003,false)
            active[1]=900001; done[900001]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            CheckPresent(900002,false); CheckPresent(900003,false)
            completed[900001]=true; active[1]=nil; Fire('QUEST_TURNED_IN',900001); Tick(100)
            CheckPresent(900002,true); CheckPresent(900003,false)
            active[1]=900002; done[900002]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            CheckPresent(900003,false)
            completed[900002]=true; active[1]=nil; Fire('QUEST_TURNED_IN',900002); Tick(100)
            CheckPresent(900003,true)
        """)

    def test_mankrik_missing_chain_link_is_corrected_locally(self):
        self.check("""
            npcs[3432]={name='Mankrik',spawns={[12]={{22,30}}}}
            quests[4921]={name='Lost in Battle',requiredLevel=14,startedBy={{3432}},finishedBy={{3432}}}
            quests[95774]={name='Her Name Is Olgra',requiredLevel=14,startedBy={{3432}}}
            UnitLevel=function() return 22 end
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function HasQuest(id)
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then return true end end
                return false
            end
            assert(HasQuest(4921) and not HasQuest(95774))
            active[1]=4921; done[4921]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            assert(not HasQuest(95774),'Objectives finished before turn-in unlocked Olgra')
            completed[4921]=true; active[1]=nil; Fire('QUEST_TURNED_IN',4921); Tick(100)
            assert(not HasQuest(4921) and HasQuest(95774))
            local found=false
            for _,pin in pairs(ns.testMinimapActive) do
                if pin.data.quests[95774] then found=true end
            end
            assert(found,'Olgra did not unlock on minimap')
            assert(quests[95774].preQuestSingle==nil and quests[95774].preQuestGroup==nil,
                'Local correction mutated provider data')
        """)

    def test_old_objective_setting_is_retired(self):
        self.check("""
            ns.db=nil; QuestLiteDB={objectives=true}; ns.LoadSettings()
            assert(ns.db.objectives==nil)
            assert(settings.objectives==nil)
        """)

    def test_availability_checkbox_invalidates_cache(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            quests[1]={requiredLevel=20,startedBy={{10}}}
            quests[2]={requiredClasses=2,startedBy={{10}}}
            assert(ns.db.filterAvailable and settings.filterAvailable)
            ns.RequestMap(); Tick(100); assert(#WorldMapFrame.pins==0)
            settings.filterAvailable:Change(false); Tick(100)
            assert(#WorldMapFrame.pins==1)
            assert(WorldMapFrame.pins[1].quests[1])
            assert(not WorldMapFrame.pins[1].quests[2],'Wrong class should stay hidden')
            settings.filterAvailable:Change(true); Tick(100)
            assert(#WorldMapFrame.pins==0,'Filtered view reused broad cache')
        """)

    def test_giver_faction_filter_preserves_hostile_item_drops(self):
        self.check("""
            UnitFactionGroup=function() return 'Alliance' end
            npcs[10]={name='Horde giver',friendlyToFaction='H',spawns={[12]={{20,30}}}}
            items[30]={name='Quest item',npcDrops={10}}
            quests[1]={startedBy={{10}}}
            quests[2]={startedBy={nil,nil,{30}}}
            ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1)
            assert(not WorldMapFrame.pins[1].quests[1])
            assert(WorldMapFrame.pins[1].quests[2],'Enemy drop sources were filtered as quest givers')
        """)

    def test_gossip_filters_only_the_checked_giver(self):
        self.check("""
            npcs[10]={name='First giver',spawns={[12]={{20,30}}}}
            npcs[11]={name='Other giver',spawns={[12]={{80,70}}}}
            quests[1]={startedBy={{10,11}}}; quests[2]={startedBy={{10}}}
            UnitGUID=function() return 'Creature-0-1-0-0-10-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=2}} end}
            Fire('GOSSIP_SHOW'); Tick(100)
            assert(#WorldMapFrame.pins==2)
            for _,pin in ipairs(WorldMapFrame.pins) do
                if pin.x==.2 then assert(pin.quests[2] and not pin.quests[1])
                else assert(pin.quests[1]) end
            end
            settings.filterAvailable:Change(false); Tick(100)
            for _,pin in ipairs(WorldMapFrame.pins) do
                if pin.x==.2 then assert(pin.quests[1] and pin.quests[2]) end
            end
            settings.filterAvailable:Change(true); Tick(100)
            for _,pin in ipairs(WorldMapFrame.pins) do
                if pin.x==.2 then assert(pin.quests[2] and not pin.quests[1]) end
            end
            SlashCmdList.QUESTLITE('refresh'); Tick(100)
            for _,pin in ipairs(WorldMapFrame.pins) do
                if pin.x==.2 then assert(pin.quests[1] and pin.quests[2]) end
            end
        """)

    def test_required_items_auto_rewards_and_breadcrumbs(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            quests[1]={requiredSourceItems={30},startedBy={{10}}}
            quests[2]={questFlags=1024,startedBy={{10}}}
            quests[3]={breadcrumbForQuestId=9,startedBy={{10}}}
            quests[4]={breadcrumbs={9},startedBy={{10}}}
            active[1]=9
            local count=0; C_Item={GetItemCount=function() return count end}
            ns.RequestMap(); Tick(100); assert(#WorldMapFrame.pins==0)
            count=1; Fire('BAG_UPDATE_DELAYED'); Tick(100)
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[1])
            assert(not WorldMapFrame.pins[1].quests[2] and not WorldMapFrame.pins[1].quests[3])
        """)

    def test_screenshot_policies_for_undead_paladin(self):
        self.check("""
            UnitLevel=function() return 22 end
            UnitRace=function() return 'Undead','Scourge',5 end
            UnitClass=function() return 'Paladin','PALADIN',2 end
            UnitFactionGroup=function() return 'Horde' end
            npcs[10]={name='Library giver',spawns={[12]={{20,30}}}}
            for _,id in ipairs({78145,78150,84398,9265}) do
                quests[id]={requiredLevel=1,requiredClasses=0,questLevel=60,startedBy={{10}}}
            end
            quests[900001]={name='Valid undead paladin quest',requiredClasses=2,requiredRaces=16,startedBy={{10}}}
            ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[900001])
            for _,id in ipairs({78145,78150,84398,9265}) do assert(not WorldMapFrame.pins[1].quests[id]) end
            settings.filterAvailable:Change(false); Tick(100)
            for _,id in ipairs({78145,78150,84398,9265}) do assert(WorldMapFrame.pins[1].quests[id]) end
        """)

    def test_aq_signet_and_herb_donations_hidden_on_both_maps(self):
        self.check("""
            npcs[10]={name='AQ NPC',spawns={[12]={{22,30}}}}
            for _,id in ipairs({8811,8819,8580,8549,8550,900001}) do
                quests[id]={name='Quest '..id,requiredLevel=1,questLevel=60,startedBy={{10}}}
            end
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function CheckHidden()
                for _,pin in ipairs(WorldMapFrame.pins) do
                    for id in pairs(pin.quests) do assert(not ns.pickupPolicy.aq[id], 'AQ world map leak '..id) end
                end
                for _,pin in pairs(ns.testMinimapActive) do
                    for id in pairs(pin.data.quests) do assert(not ns.pickupPolicy.aq[id], 'AQ minimap leak '..id) end
                end
            end
            assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[900001])
            CheckHidden()
            settings.filterAvailable:Change(false); Tick(100)
            for _,id in ipairs({8811,8819,8580,8549,8550}) do assert(WorldMapFrame.pins[1].quests[id]) end
            settings.filterAvailable:Change(true); Tick(100); CheckHidden()
            UnitGUID=function() return 'Creature-0-1-0-0-10-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {{questID=8811}} end}
            Fire('GOSSIP_SHOW'); Tick(100)
            assert(WorldMapFrame.pins[1].quests[8811].confirmed, 'Real AQ offer was not restored')
        """)

    def test_questie_12_11_conditional_pickups_and_new_pvp_tags(self):
        self.check("""
            local player={level=60,race=96,class=3,active={},skills={}}
            for _,id in ipairs({1374,1380,1381,78150,78917,79536,82208,93862}) do
                quests[id]={name='Conditional '..id,questLevel=60,requiredLevel=1}
                assert(ns.pickupPolicy.hidden[id] and not ns.test.Eligible(id,player))
                ns.db.filterAvailable=false; assert(ns.test.Eligible(id,player))
                ns.db.filterAvailable=true
            end
            for _,id in ipairs({98892,98894,98900,98902}) do
                quests[id]={name='Darkspear variant',questLevel=49,requiredLevel=1}
                assert(ns.IsPvPQuest(id),'New upstream PvP classification missing')
                ns.db.hidePvPQuests=true
                for _,strict in ipairs({true,false}) do
                    ns.db.filterAvailable=strict
                    assert(not ns.test.Eligible(id,player))
                end
                ns.db.hidePvPQuests=false
                assert(ns.test.Eligible(id,player))
            end
        """)

    def test_all_reviewed_event_categories_reject_unlisted_new_quests(self):
        self.check("""
            local player={level=22,race=5,class=2,active={},skills={},skillsKnown=true}
            local count=0
            for sort in pairs(ns.pickupPolicy.eventSorts) do
                count=count+1
                local id=900000+count
                quests[id]={requiredLevel=1,zoneOrSort=sort}
                assert(not ns.pickupPolicy.hidden[id], 'Fixture should exercise category fallback, not static IDs')
                assert(not ns.test.Eligible(id,player),'Uncovered event category '..sort)
                ns.db.filterAvailable=false; assert(ns.test.Eligible(id,player))
                ns.db.filterAvailable=true
            end
            assert(count==15)
            for _,id in ipairs({98471,98977,98983}) do
                assert(ns.pickupPolicy.hidden[id], 'Missing new Forever event quest '..id)
            end
            quests[999999]={zoneOrSort=-25} -- permanent battleground category
            assert(ns.test.Eligible(999999,player),'Ordinary battleground quests were treated as holidays')
        """)

    def test_greeting_and_detail_restore_real_offers_without_inventing_absence(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            quests[1]={startedBy={{10}}}
            quests[2]={startedBy={{10}}}
            quests[9265]={startedBy={{10}}}; completed[9265]=true
            UnitGUID=function() return 'Creature-0-1-0-0-10-000001' end
            GetQuestID=function() return 9265 end
            Fire('QUEST_DETAIL'); Tick(100)
            local pin=WorldMapFrame.pins[1]
            assert(pin.quests[1] and pin.quests[2],'Single detail dialog hid unrelated quests')
            assert(pin.quests[9265] and pin.quests[9265].confirmed,'Explicit repeatable/event offer was ignored')
            GetNumAvailableQuests=function() return 1 end
            GetAvailableQuestInfo=function() return 'Real offer',8,false,0,9265 end
            Fire('QUEST_GREETING'); Tick(100)
            pin=WorldMapFrame.pins[1]
            assert(pin.quests[9265] and not pin.quests[1] and not pin.quests[2])
            pin:GetScript('OnEnter')(pin)
            assert(QuestLiteTooltip.lines[2]:find('Available',1,true))
        """)

    def test_profession_ranks_specialization_reputation_and_wide_masks(self):
        self.check("""
            local p={active={},skills={[164]=100},skillsKnown=true,level=22,race=5,class=2}
            local learned={[3100]=true}
            IsSpellKnown=function(id) return learned[id] or false end
            quests[900001]={requiredRanks={{164,2}}}
            assert(ns.test.Eligible(900001,p))
            quests[900001].requiredRanks={{164,3}}; assert(not ns.test.Eligible(900001,p))
            quests[900001].requiredRanks={{164,-2}}; assert(not ns.test.Eligible(900001,p))
            quests[900001]={requiredSpecialization=9788}
            assert(not ns.test.Eligible(900001,p)); learned[9788]=true
            assert(ns.test.Eligible(900001,p))
            LibQuestieDB.Enum={professionKeys={BLACKSMITHING=164},specializationKeys={BLACKSMITHING_ARMOR=9788}}
            quests[900001]={requiredSpecialization=164}
            assert(not ns.test.Eligible(900001,p)); learned[9788]=false
            assert(ns.test.Eligible(900001,p))
            quests[900001]={requiredMinRep={529,3000}}
            assert(not ns.test.Eligible(900001,p))
            C_Reputation={GetFactionDataByID=function() return {currentStanding=3000} end}
            assert(ns.test.Eligible(900001,p))
            p.race=96; LibQuestieDB.Enum.raceMaskById={[96]=2^33,[5]=16}
            quests[900001]={requiredRaces=2^33}
            assert(ns.test.Eligible(900001,p))
            p.race=5; assert(not ns.test.Eligible(900001,p))
        """)

    def test_daily_reset_changes_cache_key_without_objective_progress(self):
        self.check("""
            local serverTime,reset=1000,100
            GetServerTime=function() return serverTime end
            C_DateAndTime={GetSecondsUntilDailyReset=function() return reset end}
            local first=ns.GetMapStateKey()
            serverTime=1010; reset=90; assert(first==ns.GetMapStateKey())
            serverTime=1101; reset=86399; assert(first~=ns.GetMapStateKey())
        """)

    def test_other_hidden_policies_and_unverified_tooltip_status(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            npcs[8001]={name='Excluded giver',spawns={[12]={{80,70}}}}
            quests[787]={startedBy={{10}}} -- Known absent duplicate in reference policy
            quests[900001]={startedBy={{10}}}
            quests[900002]={startedBy={{8001}}}
            ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1)
            local pin=WorldMapFrame.pins[1]
            assert(not pin.quests[787] and pin.quests[900001])
            pin:GetScript('OnEnter')(pin)
            assert(QuestLiteTooltip.lines[2]:find('Pickup',1,true))
            assert(not QuestLiteTooltip.lines[2]:find('Available',1,true))
        """)

    def test_locations_drops_turnins_and_zone_filtering(self):
        self.check("""
            npcs[10]={name='Marshal',spawns={[12]={{20,30},{-1,20}},[14]={{50,50}}}}
            npcs[11]={name='Wolf',spawns={[12]={{60,70}}}}
            objects[20]={name='Chest',spawns={[12]={{40,50}}}}
            items[30]={name='Claw',npcDrops={11},objectDrops={20},itemDrops={30}}
            quests[1]={startedBy={{10}}}
            quests[2]={objectives={[3]={{30}}}}
            quests[3]={finishedBy={{10}}}
            active[1]=2; active[2]=3; done[3]=true
            ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1, #WorldMapFrame.pins)
            local kinds={}; for _,pin in ipairs(WorldMapFrame.pins) do
                for _,entry in pairs(pin.quests) do kinds[entry.kind]=true end
            end
            assert(kinds.pickup and kinds.turnin and not kinds.objective)
            assert(#invalidated>0)
            WorldMapFrame.mapID=1411; ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==0) -- provider override maps area 14 to 1412
            WorldMapFrame.mapID=947; ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==0)
        """)

    def test_scan_cancellation_and_bounded_pins(self):
        self.check("""
            ns.db.filterAvailable=false -- synthetic IDs overlap real holiday policy
            for i=1,1000 do
                npcs[i]={name='Dense',spawns={[12]={{i/10,(i%10)*10}}}}
                quests[i]={startedBy={{i}}}
            end
            ns.RequestMap(); Tick(200)
            assert(#WorldMapFrame.pins>0 and #WorldMapFrame.pins<=750)
            local represented={}; for _,pin in ipairs(WorldMapFrame.pins) do
                for id in pairs(pin.quests) do represented[id]=true end
            end
            for i=1,1000 do assert(represented[i], 'Missing quest '..i) end
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide(); Tick(10)
            assert(#WorldMapFrame.pins==0)
            WorldMapFrame:Show(); WorldMapFrame.mapID=1412
            WorldMapFrame.provider:OnShow(); Tick(100)
            assert(#WorldMapFrame.pins==0)
        """)

    def test_graphics_reset_reapplies_sparkles(self):
        self.check("""
            cvars.outlineModeShowLootEffectWhenDisabled='0'
            Fire('CVAR_UPDATE','graphicsQuality'); Tick(25)
            assert(cvars.outlineModeShowLootEffectWhenDisabled=='1')
        """)

    def test_retired_custom_sparkles_never_enable_soft_targeting_or_poll_units(self):
        self.check("""
            assert(ns.defaults.sparkleOre==nil and ns.defaults.sparkleOther==nil)
            assert(settings.sparkleOre==nil and settings.sparkleOther==nil)
            local reads=0
            C_NamePlate={GetNamePlateForUnit=function() reads=reads+1 end}
            UnitIsGameObject=function() reads=reads+1; return true end
            local writesBefore=#writes
            Fire('PLAYER_SOFT_INTERACT_CHANGED'); Fire('NAME_PLATE_UNIT_ADDED','nameplate1'); Tick(200)
            assert(reads==0 and #writes==writesBefore,'Retired engine still polled or wrote settings')
            assert(cvars.SoftTargetInteract=='0' and cvars.SoftTargetNameplateInteract=='0')
            assert(cvars.outlineModeShowLootEffectWhenDisabled=='1')
        """)

    def test_dungeon_sentinels_become_outdoor_entrances(self):
        self.check("""
            LibQuestieDB.Support.Get=function()
                return {private={areaIdToUiMapId='return {[12]=1429}',dungeons={
                    [99]={'Test Dungeon',{10099},12,{{12,50,60}}}
                }}}
            end
            assert(ns.InitDatabase())
            npcs[10]={name='Dungeon Boss',spawns={[10099]={{-1,-1}}}}
            quests[1]={startedBy={{10}}}
            ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1)
            local pin=WorldMapFrame.pins[1]
            assert(pin.x==.5 and pin.y==.6)
            assert(pin.quests[1].label:find('inside Test Dungeon'))
        """)

    def test_tooltip_lists_quests_and_expands_on_shift(self):
        self.check("""
            local pin=CreateFrame()
            for key,value in pairs(QuestLitePinMixin) do pin[key]=value end
            pin.Icon=pin:CreateTexture(); pin.Count=pin:CreateFontString()
            pin:OnLoad()
            local data={kind='pickup',x=.2,y=.3,quests={}}
            for i=1,20 do
                quests[i]={name='Quest '..i,questLevel=i,objectivesText={'Find things'}}
                data.quests[i]={kind='pickup',label='Giver',x=.2,y=.3}
            end
            pin:OnAcquired(data); pin:OnMouseEnter()
            assert(QuestLiteTooltip.anchor=='ANCHOR_CURSOR')
            assert(#QuestLiteTooltip.lines==22)
            assert(QuestLiteTooltip.lines[1]:find('Giver'))
            assert(QuestLiteTooltip.lines[2]:find('[1] Quest 1',1,true))
            assert(QuestLiteTooltip.lines[21]:find('[20] Quest 20',1,true))
            IsShiftKeyDown=function() return true end
            Fire('MODIFIER_STATE_CHANGED','LSHIFT',1)
            assert(QuestLiteTooltip.lines[3]=='Find things')
            pin:OnReleased(); assert(pin.data==nil)
        """)

    def test_native_mouse_events_open_and_close_tooltip(self):
        self.check("""
            npcs[10]={name='Quest giver',spawns={[12]={{20,30}}}}
            quests[1]={name='Visible Quest',questLevel=10,startedBy={{10}},objectivesText={'Quest details'}}
            ns.RequestMap(); Tick(100)
            local pin=WorldMapFrame.pins[1]
            assert(pin:GetScript('OnEnter'),'MapCanvas did not wire OnEnter from XML mouse flags')
            assert(pin:GetScript('OnLeave'),'MapCanvas did not wire OnLeave from XML mouse flags')
            pin:GetScript('OnEnter')(pin)
            assert(QuestLiteTooltip:IsShown())
            assert(QuestLiteTooltip.owner==pin)
            assert(QuestLiteTooltip.lines[2]:find('Visible Quest',1,true))
            IsShiftKeyDown=function() return true end
            Fire('MODIFIER_STATE_CHANGED','LSHIFT',1)
            assert(QuestLiteTooltip.lines[3]=='Quest details')
            pin:GetScript('OnLeave')(pin)
            assert(not QuestLiteTooltip:IsShown())
        """)

    def test_continent_projection_filter_tooltip_and_zone_cache(self):
        self.check("""
            local maps={
                [1414]={mapType=2,name='Kalimdor'},
                [1429]={mapType=3,parentMapID=1414,name='Test zone'},
                [1412]={mapType=3,parentMapID=1415,name='Other continent'},
                [1415]={mapType=2,name='Eastern Kingdoms'},
            }
            C_Map.GetMapInfo=function(id) return maps[id] end
            local calls=0
            C_Map.GetMapRectOnMap=function(id,ancestor)
                calls=calls+1
                assert(id==1429 and ancestor==1414,'Projected a zone on the wrong continent')
                return .2,.6,.1,.7
            end
            npcs[10]={name='Quest giver',spawns={[12]={{20,30},{21,30}},[14]={{50,50}}}}
            quests[1]={name='Open quest',questLevel=10,startedBy={{10}}}
            quests[2]={name='Locked quest',preQuestSingle={99},startedBy={{10}}}
            WorldMapFrame.mapID=1414
            ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1 and calls==1)
            local pin=WorldMapFrame.pins[1]
            assert(math.abs(pin.x-.28)<.00001 and math.abs(pin.y-.28)<.00001)
            assert(pin.quests[1] and not pin.quests[2],'Continent bypassed chain availability')
            assert(pin.quests[1].x==.2 and pin.quests[1].y==.3)
            pin:GetScript('OnEnter')(pin)
            assert(QuestLiteTooltip.lines[3]=='  Test zone')
            IsShiftKeyDown=function() return true end
            Fire('MODIFIER_STATE_CHANGED','LSHIFT',1)
            assert(QuestLiteTooltip.lines[#QuestLiteTooltip.lines]:find('20.0, 30.0',1,true))
            WorldMapFrame.mapID=1429; ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1)
            assert(WorldMapFrame.pins[1].x==.2 and WorldMapFrame.pins[1].y==.3)
            WorldMapFrame.mapID=1414; ns.RequestMap()
            assert(#WorldMapFrame.pins==1 and calls==1,'Continent snapshot did not reuse cache')
            ns.db.filterAvailable=false; ns.RequestMap(); Tick(100)
            assert(WorldMapFrame.pins[1].quests[2],'Filter toggle was ignored on continent')
        """)

    def test_continent_missing_or_invalid_geometry_never_uses_local_coordinates(self):
        self.check("""
            C_Map.GetMapInfo=function(id)
                return {mapType=id==1414 and 2 or 3,parentMapID=1414}
            end
            WorldMapFrame.mapID=1414
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            quests[1]={startedBy={{10}}}
            for _,projection in ipairs({
                function() end,
                function() error('unavailable geometry') end,
                function() return .6,.2,.1,.7 end,
                function() return 2,3,2,3 end,
                function() return 0/0,.6,.1,.7 end,
            }) do
                C_Map.GetMapRectOnMap=projection
                ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
                assert(#WorldMapFrame.pins==0,'Invalid geometry produced misplaced pins')
            end
        """)

    def test_repeated_events_finish_scan(self):
        self.check("""
            ns.db.filterAvailable=false
            for i=1,1000 do quests[i]={startedBy={{10}}} end
            npcs[10]={name='Questgiver',spawns={[12]={{20,30}}}}
            ns.RequestMap(); Tick(5)
            local finished=false
            for i=1,120 do
                Fire('QUEST_LOG_UPDATE'); Tick(1)
                if WorldMapFrame.pins[1] then
                    local count=0
                    for id in pairs(WorldMapFrame.pins[1].quests) do count=count+1 end
                    if count==1000 then finished=true end
                end
            end
            assert(finished,'Frequent events prevented scan completion')
        """)

    def test_hover_frame_survives_meaningful_refresh(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            quests[1]={name='First Quest',questLevel=10,startedBy={{10}}}
            quests[2]={name='Second Quest',questLevel=10,startedBy={{10}}}
            ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1)
            local pin=WorldMapFrame.pins[1]
            assert(pin.width==22 and pin.Count.text=='2')
            pin:OnMouseEnter()
            assert(#QuestLiteTooltip.lines==4)
            Fire('SKILL_LINES_CHANGED'); Tick(100)
            assert(WorldMapFrame.pins[1]==pin,'Refresh replaced the hovered frame')
            assert(QuestLiteTooltip.lines[2]:find('First Quest',1,true))
            assert(QuestLiteTooltip.lines[3]:find('Second Quest',1,true))
        """)

    def test_cache_reopens_without_scan_and_ignores_objective_counters(self):
        self.check("""
            local builds=0
            local original=ns.BuildMap
            ns.BuildMap=function(...) builds=builds+1; return original(...) end
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            quests[1]={name='First Quest',startedBy={{10}}}
            ns.RequestMap(); Tick(100); assert(builds==1)
            for i=1,100 do Fire('QUEST_LOG_UPDATE') end
            Tick(100); assert(builds==1,'Unchanged log triggered a database scan')
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            WorldMapFrame:Show(); WorldMapFrame.provider:OnShow()
            assert(#WorldMapFrame.pins==1,'Warm reopen did not restore immediately')
            Tick(100); assert(builds==1,'Warm reopen scanned the database')
            active[1]=1; Fire('QUEST_LOG_UPDATE'); Tick(100)
            assert(builds==2 and #WorldMapFrame.pins==0,'Accepted quest remained cached')
        """)

    def test_cold_scan_has_no_fixed_checkpoint_frame_delay(self):
        self.check("""
            for i=1,1000 do quests[i]={startedBy={{10}}} end
            npcs[10]={name='Questgiver',spawns={[12]={{20,30}}}}
            ns.RequestMap()
            local ticks=0
            while #WorldMapFrame.pins==0 and ticks<20 do Tick(1); ticks=ticks+1 end
            assert(ticks<=5,'Cold scan still limited to a small fixed batch per frame: '..ticks)
        """)

    def test_zone_changes_reuse_eligibility_and_cache_is_bounded(self):
        self.check("""
            local enumerations=0
            local original=LibQuestieDB.Quest.GetAllIds
            LibQuestieDB.Quest.GetAllIds=function(...) enumerations=enumerations+1; return original(...) end
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            quests[1]={startedBy={{10}}}
            ns.RequestMap(); Tick(100); assert(enumerations==1)
            for id=1500,1504 do
                WorldMapFrame.mapID=id; ns.RequestMap(); Tick(100)
            end
            assert(enumerations==1,'Changing zones repeated whole-database eligibility checks')
            local builds=0; local build=ns.BuildMap
            ns.BuildMap=function(...) builds=builds+1; return build(...) end
            WorldMapFrame.mapID=1429; ns.RequestMap(); Tick(100)
            assert(builds==1,'Oldest zone was not evicted from bounded cache')
            assert(enumerations==1)
            Fire('SKILL_LINES_CHANGED'); Tick(100)
            assert(enumerations==2,'Profession change did not invalidate eligibility')
        """)

    def test_bad_saved_variables_recover(self):
        self.check("""
            ns.db=nil; QuestLiteDB='invalid'; ns.LoadSettings()
            assert(type(ns.db)=='table' and ns.db.map==true)
        """)

    def test_legacy_settings_import_preserves_options_and_original_cvars(self):
        self.check("""
            ns.db=nil; QuestLiteDB=nil
            local legacy={map=false,showLowLevel=true,levelsBelow=12,
                savedCVars={SoftTargetInteract='2',SoftTargetInteractRange='10'}}
            ForeverGuideDB=legacy
            ns.LoadSettings()
            assert(QuestLiteDB==legacy and ForeverGuideDB==nil)
            assert(not ns.db.map and ns.db.showLowLevel and ns.db.levelsBelow==12)
            assert(ns.db.savedCVars.SoftTargetInteract=='2')
            assert(ns.db.dropChances and ns.db.minimap)
            ns.db=nil
            local existing={map=true,levelsBelow=3}
            QuestLiteDB=existing; ForeverGuideDB={map=false,levelsBelow=9}
            ns.LoadSettings()
            assert(QuestLiteDB==existing and ns.db.map and ns.db.levelsBelow==3)
            assert(ForeverGuideDB==nil,'Stale legacy settings should not be saved again')
            assert(SLASH_QUESTLITE1=='/ql' and SLASH_QUESTLITE2=='/questlite')
            assert(SLASH_QUESTLITE3=='/fg' and SLASH_QUESTLITE4=='/foreverguide')
        """)

    def test_level_filter_boundaries_unknown_levels_and_confirmed_offers(self):
        self.check("""
            ns.db.showLowLevel=false; ns.db.levelsBelow=5
            local p={active={},skills={},level=22,race=1,class=1,confirmed={}}
            for _,level in ipairs({17,22,25,26,60,0,-1}) do
                quests[900001]={questLevel=level}
                assert(ns.test.Eligible(900001,p),'Hidden in-range/scaling quest '..level)
            end
            quests[900001]={}; assert(ns.test.Eligible(900001,p))
            for _,level in ipairs({1,16}) do
                quests[900001]={questLevel=level}
                assert(not ns.test.Eligible(900001,p))
                p.confirmed[900001]=true; assert(not ns.test.Eligible(900001,p))
                ns.db.filterAvailable=false; assert(not ns.test.Eligible(900001,p))
                ns.db.showLowLevel=true; assert(ns.test.Eligible(900001,p))
                ns.db.filterAvailable=true; ns.db.showLowLevel=false; p.confirmed={}
            end
            quests[900001]={questLevel=30,requiredLevel=25}
            assert(not ns.test.Eligible(900001,p),'Quest cannot be picked up by this character')
            quests[900001]={questLevel=30,requiredLevel=22}
            assert(ns.test.Eligible(900001,p),'Higher level quest is available to this character')
            ns.db.showLowLevel=true
            quests[900001]={questLevel=1,preQuestSingle={900002}}
            assert(not ns.test.Eligible(900001,p),'Show low level quests bypassed availability')
        """)

    def test_level_settings_refresh_world_map_and_minimap_and_preserve_turnins(self):
        self.check("""
            UnitLevel=function() return 22 end
            npcs[10]={name='Giver',spawns={[12]={{20,30}}}}
            for id,level in pairs({[900001]=16,[900002]=17,[900003]=25,[900004]=26}) do
                quests[id]={questLevel=level,startedBy={{10}}}
            end
            quests[900005]={questLevel=1,finishedBy={{10}}}
            active[1]=900005; done[900005]=true
            EnableMinimapMock(); ns.InitMinimap()
            settings.showLowLevel:Change(false); settings.levelsBelow:Change(5); Tick(100)
            local function Check(expected)
                local function CheckQuests(quests)
                    for id,wanted in pairs(expected) do assert((quests[id]~=nil)==wanted,'Wrong level visibility '..id) end
                    assert(quests[900005] and quests[900005].kind=='turnin')
                end
                CheckQuests(WorldMapFrame.pins[1].quests)
                local found=false
                for _,frame in ipairs(frames) do
                    if frame.point and frame.point[2]==Minimap and frame:IsShown() and frame.data then
                        CheckQuests(frame.data.quests); found=true
                    end
                end
                assert(found,'No minimap marker')
            end
            Check({[900001]=false,[900002]=true,[900003]=true,[900004]=true})
            settings.levelsBelow:Change(6); Tick(100)
            Check({[900001]=true,[900002]=true,[900003]=true,[900004]=true})
            settings.levelsBelow:Change(0); Tick(100)
            Check({[900001]=false,[900002]=false,[900003]=true,[900004]=true})
            settings.showLowLevel:Change(true); Tick(100)
            Check({[900001]=true,[900002]=true,[900003]=true,[900004]=true})
            UnitLevel=function() return 23 end
            settings.showLowLevel:Change(false); settings.levelsBelow:Change(6)
            Fire('PLAYER_LEVEL_UP'); Tick(100)
            Check({[900001]=false,[900002]=true,[900003]=true,[900004]=true})
        """)

    def test_level_settings_saved_value_validation(self):
        self.check("""
            for _,bad in ipairs({'bad',false,-1,81,math.huge,0/0}) do
                ns.db=nil; QuestLiteDB={levelsBelow=bad,levelsAbove=bad}; ns.LoadSettings()
                assert(not ns.db.showLowLevel and ns.db.levelsBelow==5 and ns.db.levelsAbove==nil)
            end
            ns.db=nil; QuestLiteDB={levelsBelow=6.8,levelsAbove=0,showLowLevel=false}; ns.LoadSettings()
            assert(ns.db.levelsBelow==6 and ns.db.levelsAbove==nil and not ns.db.showLowLevel)
        """)

    def test_minimap_pickups_turnins_hover_and_toggle(self):
        self.check("""
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            npcs[10]={name='Nearby giver',spawns={[12]={{22,30}}}}
            npcs[11]={name='Nearby finisher',spawns={[12]={{20,32}}}}
            npcs[12]={name='Distant giver',spawns={[12]={{80,80}}}}
            quests[1]={name='Pickup',startedBy={{10}}}
            quests[2]={name='Turn-in',finishedBy={{11}}}
            quests[3]={name='Distant',startedBy={{12}}}
            quests[4]={name='Objective',objectives={[1]={{10}}}}
            active[1]=2; active[2]=4; done[2]=true
            EnableMinimapMock(); ns.InitMinimap(); Tick(100)
            local count,kinds=0,{}
            for _,pin in pairs(ns.testMinimapActive) do
                count=count+1; kinds[pin.data.kind]=true
                assert(not pin.data.quests[3] and not pin.data.quests[4])
                assert(pin:GetScript('OnEnter') and pin:GetScript('OnLeave'))
                pin:GetScript('OnEnter')(pin)
                assert(QuestLiteTooltip:IsShown() and QuestLiteTooltip.owner==pin)
                pin:GetScript('OnLeave')(pin)
                assert(not QuestLiteTooltip:IsShown())
            end
            assert(count==2 and kinds.pickup and kinds.turnin)
            settings.minimap:Change(false); Tick(10)
            assert(next(ns.testMinimapActive)==nil)
            settings.map:Change(false)
            settings.minimap:Change(true); Tick(100)
            assert(next(ns.testMinimapActive),'Minimap incorrectly depends on world-map toggle')
        """)

    def test_minimap_position_rotation_zoom_and_missing_coordinates(self):
        self.check("""
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            npcs[10]={name='East giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); Tick(100)
            local pin=select(2,next(ns.testMinimapActive))
            assert(math.abs(pin.point[4]-14)<.001 and math.abs(pin.point[5])<.001)
            cvars.rotateMinimap='1'; miniFacing=math.pi/2; Tick(3)
            pin=select(2,next(ns.testMinimapActive))
            assert(math.abs(pin.point[4])<.001 and math.abs(pin.point[5]+14)<.001)
            miniRadius=200; Tick(3)
            pin=select(2,next(ns.testMinimapActive))
            assert(math.abs(pin.point[5]+7)<.001)
            miniPX=nil; Tick(3); assert(next(ns.testMinimapActive)==nil)
            miniPX=.2; Tick(3); assert(next(ns.testMinimapActive))
            miniMapID=1412; Fire('ZONE_CHANGED_NEW_AREA'); Tick(100)
            assert(next(ns.testMinimapActive)==nil,'Icons from old zone remained')
        """)

    def test_minimap_uses_availability_filter_without_rescanning_on_movement(self):
        self.check("""
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            quests[2]={requiredLevel=20,startedBy={{10}}}
            local builds=0; local build=ns.BuildMap
            ns.BuildMap=function(...) builds=builds+1; return build(...) end
            EnableMinimapMock(); ns.InitMinimap(); Tick(100)
            assert(builds==1)
            local pin=select(2,next(ns.testMinimapActive))
            assert(pin.data.quests[1] and not pin.data.quests[2])
            local frameCount=#frames
            for i=1,30 do miniPX=.2+i*.0001; Tick(3) end
            assert(builds==1,'Movement caused database scans')
            assert(#frames==frameCount,'Movement allocated new marker frames instead of reusing the pool')
            settings.filterAvailable:Change(false); Tick(100)
            pin=select(2,next(ns.testMinimapActive))
            assert(pin.data.quests[1] and pin.data.quests[2])
            active[1]=1; Fire('QUEST_LOG_UPDATE'); Tick(100)
            pin=select(2,next(ns.testMinimapActive))
            assert(not pin.data.quests[1] and pin.data.quests[2])
        """)

    def test_minimap_projection_clips_round_and_square_edges(self):
        self.check("""
            local position=ns.testMinimapPosition
            local x,y=position(50,0,100,nil,70,70,false)
            assert(x==35 and y==0)
            assert(position(89,0,100,nil,70,70,false)==nil)
            assert(position(70,70,100,nil,70,70,false)==nil)
            assert(position(70,70,100,nil,70,70,true)~=nil)
            x,y=position(0,-50,100,nil,70,70,false)
            assert(x==0 and y==35)
        """)

    def test_marker_atlases_and_hover_keep_fixed_size(self):
        self.check("""
            C_Texture={GetAtlasInfo=function(name)
                if name=='QuestNormal' or name=='QuestTurnin' then return {width=32,height=32} end
            end}
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            ns.RequestMap(); Tick(100)
            local pin=WorldMapFrame.pins[1]
            assert(pin.Icon.atlas=='QuestNormal')
            pin:OnMouseEnter(); assert(pin.width==22)
            pin:OnMouseLeave(); assert(pin.width==22)
            EnableMinimapMock(); ns.InitMinimap(); Tick(100)
            local mini=select(2,next(ns.testMinimapActive))
            assert(mini.Icon.atlas=='QuestNormal')
            mini:GetScript('OnEnter')(mini); assert(mini.width==18)
            mini:GetScript('OnLeave')(mini); assert(mini.width==18)
            ns.SetMarkerIcon(mini.Icon,'turnin'); assert(mini.Icon.atlas=='QuestTurnin')
            C_Texture.GetAtlasInfo=function() return nil end
            ns.SetMarkerIcon(mini.Icon,'pickup')
            assert(mini.Icon.texture=='Interface\\\\GossipFrame\\\\AvailableQuestIcon')
        """)

    def test_minimap_hover_modifier_keys_and_world_refresh_use_shared_tooltip(self):
        self.check("""
            npcs[10]={name='Nearby giver',spawns={[12]={{22,30}}}}
            quests[1]={name='Nearby quest',questLevel=10,startedBy={{10}},objectivesText={'Quest details'}}
            EnableMinimapMock(); ns.InitMinimap(); Tick(100)
            local pin=select(2,next(ns.testMinimapActive))
            assert(pin and pin.OnMouseEnter==nil,'Minimap frame must not inherit the map pin mixin')
            pin:GetScript('OnEnter')(pin)
            assert(QuestLiteTooltip.owner==pin and #QuestLiteTooltip.lines==3)
            IsShiftKeyDown=function() return true end
            Fire('MODIFIER_STATE_CHANGED','LSHIFT',1)
            assert(QuestLiteTooltip.owner==pin and QuestLiteTooltip.lines[3]=='Quest details')
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(QuestLiteTooltip:IsShown() and QuestLiteTooltip.owner==pin)
            assert(QuestLiteTooltip.lines[3]=='Quest details')
            IsShiftKeyDown=function() return false end
            Fire('MODIFIER_STATE_CHANGED','LSHIFT',0)
            assert(#QuestLiteTooltip.lines==3 and QuestLiteTooltip.owner==pin)
            pin:GetScript('OnLeave')(pin)
            Fire('MODIFIER_STATE_CHANGED','LCTRL',1)
            assert(not QuestLiteTooltip:IsShown())
        """)

    def test_world_map_close_does_not_dismiss_minimap_hover(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local pin=select(2,next(ns.testMinimapActive))
            pin:GetScript('OnEnter')(pin)
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            assert(QuestLiteTooltip:IsShown() and ns.IsMarkerHovered(pin))
            IsShiftKeyDown=function() return true end
            Fire('MODIFIER_STATE_CHANGED','LSHIFT',1)
            assert(QuestLiteTooltip.owner==pin)
        """)

    def test_minimap_quick_edge_exit_and_return_restores_visible_frame(self):
        self.check("""
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); Tick(102)
            local key,pin=next(ns.testMinimapActive)
            miniPX=-.1; Tick(1); assert(not pin:IsShown())
            miniPX=.2; Tick(1)
            assert(ns.testMinimapActive[key]==pin and pin:IsShown(),'Returning icon stayed hidden')
            Tick(12); assert(pin:IsShown(),'Stationary redraw left icon hidden')
        """)

    def test_minimap_hover_refreshes_same_id_pickup_to_turnin(self):
        self.check("""
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}},finishedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); Tick(100)
            local pin=select(2,next(ns.testMinimapActive))
            pin:GetScript('OnEnter')(pin)
            assert(QuestLiteTooltip.lines[2]:find('Pickup',1,true))
            active[1]=1; done[1]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            assert(QuestLiteTooltip.owner==pin and QuestLiteTooltip.lines[2]:find('Complete',1,true),
                'Hovered tooltip kept the previous quest status')
        """)

    def test_minimap_invalid_geometry_is_hidden_and_recovers(self):
        self.check("""
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); Tick(100)
            for _,bad in ipairs({0/0,math.huge,-math.huge}) do
                miniPX=bad; Tick(3)
                assert(next(ns.testMinimapActive)==nil,'Invalid player coordinates produced a marker')
                miniPX=.2; Tick(3); assert(next(ns.testMinimapActive))
                miniRadius=bad; Tick(3)
                assert(next(ns.testMinimapActive)==nil,'Invalid radius produced a marker')
                miniRadius=100; Tick(3); assert(next(ns.testMinimapActive))
            end
            C_Map.GetMapWorldSize=function() return math.huge,1000 end
            Tick(3); assert(next(ns.testMinimapActive)==nil)
            C_Map.GetMapWorldSize=function() return 1000,1000 end
            Tick(3); assert(next(ns.testMinimapActive))
        """)

    def test_cvar_restoration_ignores_unknown_keys_and_malformed_values(self):
        self.check("""
            cvars.unrelatedSetting='1'
            ns.db.savedCVars={unrelatedSetting='9'}
            cvars.SoftTargetInteract='3'
            ns.db.savedCVars.SoftTargetInteract={invalid=true}
            SlashCmdList.QUESTLITE('off')
            assert(cvars.unrelatedSetting=='1','Restoration changed an unmanaged setting')
            assert(cvars.SoftTargetInteract=='3','Malformed saved value was written to the client')
            assert(cvars.SoftTargetInteractRange=='10')
        """)

    def test_inline_drop_chance_does_not_match_partial_item_names(self):
        self.check("""
            quests[1]={objectives={[3]={{100}}}}; active[1]=1
            items[100]={name='Tooth',npcDrops={10}}; Fire('QUEST_LOG_UPDATE')
            local tip=CreateFrame('GameTooltip'); tip:SetOwner(UIParent,'ANCHOR_NONE')
            AddNativeTooltipLine(tip,'0/1 Sharp Tooth')
            AddNativeTooltipLine(tip,'0/1 Tooth Fragment')
            AddNativeTooltipLine(tip,'0/1 Tooth')
            ns.testDropChances.UnitTooltip(tip,{guid='Creature-0-1-0-0-10-000001'})
            assert(tip.lines[1]=='0/1 Sharp Tooth' and tip.lines[2]=='0/1 Tooth Fragment')
            assert(tip.lines[3]=='0/1 Tooth (40%)')
        """)

    def test_earthen_echo_requires_elder_knowledge_turnin_on_both_maps(self):
        self.check("""
            UnitLevel=function() return 31 end
            npcs[9087]={name='Bashana Runetotem',spawns={[12]={{22,30}}}}
            quests[98823]={name='Earthen Echo',questLevel=31,requiredLevel=24,
                sourceItemId=287958,startedBy={{9087}}}
            -- A normal quest-provided item must not become a pickup requirement.
            quests[900001]={sourceItemId=900002,startedBy={{9087}}}
            C_Item={GetItemCount=function() return 1 end}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(wanted)
                assert(#WorldMapFrame.pins==1 and WorldMapFrame.pins[1].quests[900001])
                assert((WorldMapFrame.pins[1].quests[98823]~=nil)==wanted)
                local pin=select(2,next(ns.testMinimapActive))
                assert(pin and pin.data.quests[900001])
                assert((pin.data.quests[98823]~=nil)==wanted)
            end
            Check(false)
            active[1]=95664; done[95664]=true; Fire('QUEST_LOG_UPDATE'); Tick(100); Check(false)
            completed[95664]=true; active={}
            C_Item={GetItemCount=function() return 0 end}
            Fire('QUEST_TURNED_IN',95664); Tick(100); Check(true)
            completed[95664]=nil; Fire('FORCE_REFRESH'); ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100); Check(false)
            settings.filterAvailable:Change(false); Tick(100); Check(true)
            settings.filterAvailable:Change(true); Tick(100); Check(false)
            local player={active={},skills={},level=31,race=1,class=1,confirmed={[98823]=true}}
            assert(not ns.test.Eligible(98823,player),'NPC confirmation bypassed prerequisite turn-in')
            completed[95664]=true
            C_Item.GetItemCount=function() error('Restricted inventory query') end
            assert(ns.test.Eligible(98823,player),'Quest-provided relic incorrectly became a pickup requirement')
        """)

    def test_screenshot_season_class_and_chain_rules_on_both_maps(self):
        self.check("""
            UnitLevel=function() return 25 end
            UnitRace=function() return 'Undead','Scourge',5 end
            UnitClass=function() return 'Paladin','PALADIN',2 end
            UnitFactionGroup=function() return 'Horde' end
            npcs[210995]={name='Alonso',spawns={[12]={{20,30}}}}
            npcs[267214]={name="Va'xug Firefure",spawns={[12]={{22,30}}}}
            for _,id in ipairs({78132,78133,78134}) do
                quests[id]={name='Dragonslayer '..id,questLevel=25,requiredLevel=15,requiredClasses=0,startedBy={{210995}}}
            end
            quests[98251]={name='Never Coming Back',questLevel=23,requiredLevel=18,requiredClasses=0,
                requiredRaces=8589934770,startedBy={{267214}},finishedBy={{267214}}}
            quests[98252]={name='A Void Path',questLevel=23,requiredLevel=18,requiredClasses=0,
                requiredRaces=8589934770,startedBy={{267214}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(id,wanted)
                local found=false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then found=true end end
                assert(found==wanted,'Wrong world map visibility '..id)
                found=false
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then found=true end end
                assert(found==wanted,'Wrong minimap visibility '..id)
            end
            for _,id in ipairs({78132,78133,78134,98252}) do Check(id,false) end
            Check(98251,true) -- A Warlock NPC does not make this Warlock-only.
            active[1]=98251; done[98251]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(98252,false); Check(98251,true) -- Ready turn-in remains visible.
            active={}; completed[98251]=true; Fire('QUEST_TURNED_IN',98251); Tick(100)
            Check(98251,false); Check(98252,true)
            settings.filterAvailable:Change(false); Tick(100)
            for _,id in ipairs({78132,78133,78134}) do Check(id,false) end -- Wrong class even in broad view.
            UnitClass=function() return 'Warrior','WARRIOR',1 end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            for _,id in ipairs({78132,78133,78134}) do Check(id,true) end
            local classified=false
            for _,pin in ipairs(WorldMapFrame.pins) do
                if pin.quests[78132] then
                    pin:OnMouseEnter()
                    for _,line in ipairs(QuestLiteTooltip.lines) do
                        if line:find('Season of Discovery / Warrior',1,true) then classified=true end
                    end
                end
            end
            assert(classified,'Unfiltered seasonal quest was not labelled')
            settings.filterAvailable:Change(true); Tick(100)
            for _,id in ipairs({78132,78133,78134}) do Check(id,false) end
            local player={active={},skills={},level=25,race=5,class=1,confirmed={[78132]=true}}
            assert(not ns.test.Eligible(78132,player),'Confirmed offer restored unsupported SoD record')
            player.confirmed={}; player.race=1
            assert(not ns.test.Eligible(98251,player) and not ns.test.Eligible(98252,player),
                'Horde-only quest leaked for an Alliance race')
            player.confirmed={[98251]=true,[98252]=true}
            assert(not ns.test.Eligible(98251,player) and not ns.test.Eligible(98252,player),
                'Confirmed NPC offer bypassed faction restrictions')
            player.confirmed={}
            ns.db.filterAvailable=false
            assert(not ns.test.Eligible(98251,player) and not ns.test.Eligible(98252,player),
                'Broad view bypassed the faction race mask')
            ns.db.filterAvailable=true
            for _,race in ipairs({2,5,6,8,96}) do
                player.race=race
                assert(ns.test.Eligible(98252,player),'Eligible Horde race was rejected: '..race)
            end
            UnitClass=function() return 'Paladin','PALADIN',2 end
            UnitRace=function() return 'Human','Human',1 end
            UnitFactionGroup=function() return 'Alliance' end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            Check(98251,false); Check(98252,false)
        """)

    def test_undead_paladin_chain_waits_for_each_turnin_on_both_maps(self):
        self.check("""
            UnitLevel=function() return 26 end
            UnitRace=function() return 'Undead','Scourge',5 end
            UnitClass=function() return 'Paladin','PALADIN',2 end
            UnitFactionGroup=function() return 'Horde' end
            local chain={91858,91859,91860,91861,91862,96204,95034,95036,95111,95125,95126,95140}
            npcs[10]={name='Chain giver',spawns={[12]={{22,30}}}}
            for _,id in ipairs(chain) do
                quests[id]={name='Paladin step '..id,questLevel=25,requiredLevel=20,
                    requiredClasses=2,requiredRaces=16,startedBy={{10}},finishedBy={{10}}}
            end
            quests[411]={name='Thule Ravenclaw',finishedBy={{10}}}
            active={411}; done[411]=true
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(id,wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted,'Wrong world chain visibility '..id)
                assert(mini==wanted,'Wrong minimap chain visibility '..id)
            end
            for index,id in ipairs(chain) do
                for nextIndex,nextID in ipairs(chain) do Check(nextID,nextIndex==index) end
                Check(411,true)
                active={411,id}; Fire('QUEST_LOG_UPDATE'); Tick(100)
                Check(id,false)
                if chain[index+1] then Check(chain[index+1],false) end
                done[id]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
                Check(id,true) -- Ready turn-in remains visible, future pickup does not.
                if chain[index+1] then Check(chain[index+1],false) end
                completed[id]=true; active={411}; done[id]=nil
                Fire('QUEST_TURNED_IN',id); Tick(100)
                Check(id,false); Check(411,true)
            end
            completed={}; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            settings.filterAvailable:Change(false); Tick(100)
            for _,id in ipairs(chain) do Check(id,true) end
            settings.filterAvailable:Change(true); Tick(100)
            for index,id in ipairs(chain) do Check(id,index==1) end
            local player={active={},skills={},level=26,race=5,class=2,confirmed={}}
            for index=2,#chain do
                local id,previous=chain[index],chain[index-1]
                player.confirmed={[id]=true}
                assert(not ns.test.Eligible(id,player),'Confirmed offer bypassed chain '..id)
                completed[previous]=true
                assert(ns.test.Eligible(id,player),'Turn-in did not unlock '..id)
                player.class=1; assert(not ns.test.Eligible(id,player),'Wrong class accepted '..id)
                player.class=2; player.race=1
                assert(not ns.test.Eligible(id,player),'Wrong race accepted '..id)
                player.race=5; completed[previous]=nil
            end
        """)

    def test_scout_support_and_valuable_vantages_require_turnins_on_both_maps(self):
        self.check("""
            UnitLevel=function() return 25 end
            UnitRace=function() return 'Undead','Scourge',5 end
            UnitClass=function() return 'Paladin','PALADIN',2 end
            UnitFactionGroup=function() return 'Horde' end
            npcs[2215]={name='High Executor Darthalia',spawns={[12]={{22,30}}}}
            quests[528]={name='Battle of Hillsbrad',finishedBy={{2215}}}
            quests[98094]={name='Scout Support',questLevel=25,requiredLevel=19,
                sourceItemId=279394,requiredRaces=8589934770,startedBy={{2215}},finishedBy={{2215}}}
            quests[98095]={name='Valuable Vantages',questLevel=25,requiredLevel=19,
                requiredRaces=8589934770,startedBy={{2215}},finishedBy={{2215}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            local function Check(id,wanted)
                local world,mini=false,false
                for _,pin in ipairs(WorldMapFrame.pins) do if pin.quests[id] then world=true end end
                for _,pin in pairs(ns.testMinimapActive) do if pin.data.quests[id] then mini=true end end
                assert(world==wanted and mini==wanted,'Scout chain visibility wrong '..id)
            end
            Check(98094,false); Check(98095,false)
            active={528}; done[528]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(528,true); Check(98094,false); Check(98095,false)
            C_Item={GetItemCount=function() return 0 end}
            UnitGUID=function() return 'Creature-0-1-0-0-2215-000001' end
            C_GossipInfo={GetAvailableQuests=function() return {} end}
            Fire('GOSSIP_SHOW'); Tick(100)
            completed[528]=true; active={}; Fire('QUEST_TURNED_IN',528); Tick(100)
            Check(98094,true); Check(98095,false)
            active={98094}; done[98094]=true; Fire('QUEST_LOG_UPDATE'); Tick(100)
            Check(98094,true); Check(98095,false)
            completed[98094]=true; active={}; Fire('QUEST_TURNED_IN',98094); Tick(100)
            Check(98094,false); Check(98095,true)
            completed={}; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            settings.filterAvailable:Change(false); Tick(100)
            Check(98094,true); Check(98095,true)
            settings.filterAvailable:Change(true); Tick(100)
            Check(98094,false); Check(98095,false)
            local player={active={},skills={},level=25,race=5,class=2,confirmed={[98094]=true,[98095]=true}}
            assert(not ns.test.Eligible(98094,player) and not ns.test.Eligible(98095,player))
        """)

    def test_verified_item_chain_corrections_require_turnin_not_objective_completion(self):
        self.check("""
            for _,pair in ipairs({{98823,95664},{98824,95810},{95883,95884},{95885,95883},
                {92458,92432},{92459,92458},{96984,92434},{97287,96984}}) do
                local id,previous=pair[1],pair[2]
                completed={}; done={}
                quests[id]={sourceItemId=999999}
                -- QuestieDB 1.0.13 supplies these two links natively.
                if id==95883 or id==95885 then quests[id].preQuestSingle={previous} end
                local player={active={},skills={},level=80,race=1,class=1,confirmed={[id]=true}}
                assert(not ns.test.Eligible(id,player),'Premature follow-up '..id)
                player.active[previous]=true; done[previous]=true
                assert(not ns.test.Eligible(id,player),'Objectives bypassed turn-in '..id)
                player.active[previous]=nil; completed[previous]=true
                C_Item={GetItemCount=function() return 0 end}
                assert(ns.test.Eligible(id,player),'Provided item incorrectly required for '..id)
            end
        """)

    def test_minimap_cancels_scan_when_returning_to_cached_zone(self):
        self.check("""
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); Tick(100)
            local original=ns.BuildMap
            local obsoleteFinished=false
            ns.BuildMap=function(id,...)
                coroutine.yield()
                if id==1412 then obsoleteFinished=true end
                return original(id,...)
            end
            miniMapID=1412; Fire('ZONE_CHANGED_NEW_AREA'); Tick(1)
            miniMapID=1429; Fire('ZONE_CHANGED_NEW_AREA'); Tick(6)
            assert(not obsoleteFinished,'Obsolete zone scan completed after returning to cached zone')
            assert(next(ns.testMinimapActive),'Returning to cached zone lost its icons')
        """)

    def test_database_scan_failures_stop_cleanly_and_explicit_refresh_recovers(self):
        self.check("""
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); ns.RequestMap(); Tick(100)
            assert(#WorldMapFrame.pins==1 and next(ns.testMinimapActive))
            local original=ns.BuildMap
            local failures=0
            ns.BuildMap=function() failures=failures+1; error('Synthetic provider failure') end
            ns.RequestMap(nil,'FORCE_REFRESH'); Tick(20)
            assert(#WorldMapFrame.pins==0 and next(ns.testMinimapActive)==nil)
            assert(ns.mapStatus:find('scan stopped',1,true))
            local stoppedCount=failures
            Tick(100); assert(failures==stoppedCount,'Failed scans kept retrying every frame')
            ns.BuildMap=original; ns.RequestMap(nil,'FORCE_REFRESH'); Tick(100)
            assert(#WorldMapFrame.pins==1 and next(ns.testMinimapActive),'Refresh did not recover after provider failure')
        """)

    def test_minimap_group_identity_and_movement_between_range_updates(self):
        self.check("""
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            npcs[10]={name='Giver',spawns={[12]={{22,30}}}}
            quests[1]={startedBy={{10}}}
            EnableMinimapMock(); ns.InitMinimap(); Tick(102)
            local key,pin=next(ns.testMinimapActive)
            local frameCount=#frames
            local startX=pin.point[4]
            -- One 50ms frame is shorter than the 120ms range/group interval.
            miniPX=miniPX+.0001; Tick(1)
            assert(pin.point[4]<startX,'Minimap position waited for a range/group update')
            assert(ns.testMinimapActive[key]==pin)
            pin:GetScript('OnEnter')(pin)
            for i=1,20 do
                miniPX=.2+i*.0002; Tick(3)
                assert(ns.testMinimapActive[key]==pin,'Movement changed marker group identity')
                assert(QuestLiteTooltip:IsShown() and QuestLiteTooltip.owner==pin)
            end
            cvars.rotateMinimap='1'; miniFacing=.2; Tick(3)
            miniRadius=200; Tick(3)
            assert(ns.testMinimapActive[key]==pin and #frames==frameCount+1)
            assert(pin.width==18)
        """)

    def test_minimap_dense_hub_bounds_pool_without_losing_visible_quests(self):
        self.check("""
            ns.db.filterAvailable=false
            WorldMapFrame:Hide(); WorldMapFrame.provider:OnHide()
            local id=0
            for x=-8,8 do for y=-8,8 do
                id=id+1
                npcs[id]={name='Giver '..id,spawns={[12]={{20+x,30+y}}}}
                quests[id]={startedBy={{id}}}
            end end
            EnableMinimapMock(); GetMinimapShape=function() return 'SQUARE' end
            ns.InitMinimap(); Tick(150)
            local count,represented=0,{}
            for _,pin in pairs(ns.testMinimapActive) do
                count=count+1
                for questID in pairs(pin.data.quests) do represented[questID]=true end
            end
            assert(count<=64 and count>0)
            for questID=1,id do assert(represented[questID],'Visible quest was lost: '..questID) end
        """)


if __name__ == '__main__':
    unittest.main(verbosity=2)
