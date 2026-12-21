(function () {
  "use strict";

  var SUPPORTED_SCHEMAS = ["WE-DESKTOP-5.1.0"];
  var latest = null;
  var initialized = false;
  var activeOverlay = null;
  var overlayOpener = null;
  var mapView = { scale: 1, x: 0, y: 0, selectedId: null, authoritativeLevel: "regional" };
  var requestGeneration = 0;
  var appliedGeneration = -1;
  var appliedSequence = -1;
  var refreshInFlight = false;
  var refreshQueued = false;
  var lastPresentationId = null;
  var lastCombatKey = null;
  var lastSceneKey = null;
  var sceneOpenTimer = null;
  var forgeState = "initial";
  var bootstrapState = {};
  var gptEntrySaved = false;
  var pendingNewGameRequestId = null;

  function byId(id) { return document.getElementById(id); }
  function clear(root) { while (root && root.firstChild) { root.removeChild(root.firstChild); } }
  function node(tag, className, text) {
    var value = document.createElement(tag);
    if (className) { value.className = className; }
    if (text !== undefined && text !== null) { value.textContent = String(text); }
    return value;
  }
  function sectionTitle(text) { return node("h2", "section-title", text); }
  function safeArray(value) { return Array.isArray(value) ? value : []; }
  function safeObject(value) { return value && typeof value === "object" && !Array.isArray(value) ? value : {}; }
  function apiReady() { return window.pywebview && window.pywebview.api; }
  function numberText(value) {
    var numeric = Number(value || 0);
    return Number.isInteger(numeric) ? String(numeric) : numeric.toFixed(2).replace(/\.?0+$/, "");
  }
  function shortText(value, limit) {
    var text = String(value || "").trim();
    return text.length > limit ? text.slice(0, Math.max(0, limit - 1)) + "…" : text;
  }
  function formatWorldTime(value) {
    var text = String(value || "").trim();
    var match = /^(\d{4,})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(text);
    if (!match) { return shortText(text, 120); }
    var months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    var month = months[Math.max(0, Math.min(11, Number(match[2]) - 1))];
    return Number(match[3]) + " " + month + " " + match[1] + ", " + match[4] + ":" + match[5];
  }
  function initials(name) {
    var parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
    return (parts.slice(0, 2).map(function (part) { return part.charAt(0); }).join("") || "?").toUpperCase();
  }
  function emptyState(title, message) {
    var box = node("div", "empty-state");
    box.append(node("strong", "", title), node("span", "", message));
    return box;
  }
  function dataCard(title, lines) {
    var card = node("article", "data-card");
    card.appendChild(node("h3", "", title));
    safeArray(lines).forEach(function (line) { card.appendChild(node("p", "", line)); });
    return card;
  }
  function showNotice(message) {
    var notice = byId("notice");
    notice.textContent = message || "";
    notice.classList.toggle("hidden", !message);
  }

  function renderPbemPolicy(value) {
    var enabled = safeObject(value).enabled === true;
    var toggle = byId("pbem-policy-toggle");
    toggle.checked = enabled;
    byId("pbem-policy-label").textContent = enabled ? "On" : "Off";
    byId("pbem-policy-status").textContent = enabled
      ? "PBEM compatibility policy on"
      : "PBEM policy off · normal game rules active";
  }

  async function setPbemPolicy(enabled) {
    var toggle = byId("pbem-policy-toggle");
    toggle.disabled = true;
    try {
      if (!apiReady() || !window.pywebview.api.set_pbem_policy) { throw new Error("unavailable"); }
      var result = await window.pywebview.api.set_pbem_policy(enabled === true);
      if (!result || !result.ok) { throw new Error("rejected"); }
      bootstrapState.pbem_policy = result;
      renderPbemPolicy(result);
      showNotice(result.message || "PBEM policy setting saved.");
    } catch (_error) {
      renderPbemPolicy(safeObject(bootstrapState).pbem_policy);
      showNotice("The PBEM policy setting could not be changed.");
    } finally {
      toggle.disabled = false;
    }
  }

  function renderHeader(data) {
    var campaign = safeObject(data.campaign);
    var slot = safeObject(data.save_slot);
    byId("campaign-name").textContent = campaign.name || slot.display_name || "No game selected";
    byId("campaign-meta").textContent = [
      safeObject(data.location).name,
      formatWorldTime(campaign.world_time),
      campaign.weather
    ].filter(Boolean).join(" · ") || (slot.slot_id ? "Ready for ChatGPT to create this world." : "Choose New Game to begin.");
    var continueButton = byId("play-chatgpt-button");
    continueButton.textContent = slot.slot_id && !slot.started ? "Create World in ChatGPT" : "Continue";
  }

  function campaignDate(slot) {
    var value = slot.last_played_at || slot.updated_at || slot.created_at;
    if (!value) { return slot.started ? "Autosaved" : "Not started"; }
    var parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? "Autosaved" : "Saved " + parsed.toLocaleString();
  }

  function resetProjectionOrdering() {
    appliedSequence = -1;
    lastPresentationId = null;
    lastCombatKey = null;
    lastSceneKey = null;
  }

  async function campaignAction(action, payload) {
    if (!apiReady() || !window.pywebview.api.campaigns) { return null; }
    return window.pywebview.api.campaigns(action, payload || {});
  }

  async function chooseCampaign(slotId) {
    var output = byId("campaigns-output");
    output.textContent = "Opening campaign…";
    try {
      var result = await campaignAction("select", { slot_id: slotId });
      if (!result || !result.ok) {
        output.textContent = "That campaign could not be opened.";
        return;
      }
      resetProjectionOrdering();
      closeOverlay("campaigns-dialog", false);
      await refresh();
      showNotice(safeObject(result.slot).started ? "Campaign selected. Continue when ready." : "New game selected. Continue so ChatGPT can create it.");
    } catch (_error) {
      output.textContent = "That campaign could not be opened.";
    }
  }

  async function changeCampaignArchive(slotId, archived) {
    var output = byId("campaigns-output");
    output.textContent = archived ? "Archiving campaign…" : "Restoring campaign…";
    try {
      var result = await campaignAction(archived ? "archive" : "restore", { slot_id: slotId });
      output.textContent = result && result.ok ? (archived ? "Campaign archived. Its save is intact." : "Campaign restored.") : "The campaign was not changed.";
      resetProjectionOrdering();
      await refresh();
      await renderCampaignList();
    } catch (_error) {
      output.textContent = "The campaign was not changed.";
    }
  }

  function campaignCard(slot, activeSlotId) {
    var card = node("article", "campaign-card");
    var heading = node("div", "campaign-card-heading");
    var title = node("h3", "", slot.display_name || "Untitled campaign");
    var badge = node("span", "campaign-badge", slot.status === "archived" ? "Archived" : slot.slot_id === activeSlotId ? "Current" : slot.started ? "Ready" : "New");
    heading.append(title, badge);
    var character = safeObject(slot.active_character);
    var details = [
      character.name ? character.name + " · Level " + numberText(character.level || 1) : "World and character not created yet",
      slot.world_time ? formatWorldTime(slot.world_time) : "",
      campaignDate(slot)
    ].filter(Boolean).join(" · ");
    card.append(heading, node("p", "campaign-card-meta", details));
    var actions = node("div", "campaign-card-actions");
    if (slot.status === "archived") {
      var restore = node("button", "quiet-button", "Restore");
      restore.type = "button";
      restore.addEventListener("click", function () { changeCampaignArchive(slot.slot_id, false); });
      actions.appendChild(restore);
    } else {
      var select = node("button", slot.slot_id === activeSlotId ? "quiet-button" : "primary-button", slot.slot_id === activeSlotId ? "Selected" : "Select");
      select.type = "button";
      select.disabled = slot.slot_id === activeSlotId;
      select.addEventListener("click", function () { chooseCampaign(slot.slot_id); });
      var archive = node("button", "quiet-button", "Archive");
      archive.type = "button";
      archive.addEventListener("click", function () { changeCampaignArchive(slot.slot_id, true); });
      actions.append(select, archive);
    }
    card.appendChild(actions);
    return card;
  }

  async function renderCampaignList() {
    var root = byId("campaign-list");
    var output = byId("campaigns-output");
    clear(root);
    root.appendChild(node("p", "muted", "Loading saved games…"));
    try {
      var result = await campaignAction("list", { include_archived: byId("show-archived").checked });
      clear(root);
      if (!result || !result.ok) {
        root.appendChild(emptyState("Campaigns unavailable", "The local save menu did not answer."));
        return;
      }
      var slots = safeArray(result.slots);
      if (!slots.length) {
        root.appendChild(emptyState("No saved games yet", "Choose New Game to create your first separate adventure."));
      } else {
        slots.forEach(function (slot) { root.appendChild(campaignCard(safeObject(slot), result.active_slot_id)); });
      }
      output.textContent = result.truncated ? "Showing the 50 most recent campaigns." : "";
    } catch (_error) {
      clear(root);
      root.appendChild(emptyState("Campaigns unavailable", "The local save menu did not answer."));
    }
  }

  async function createNewGame() {
    var field = byId("new-game-name");
    var output = byId("new-game-output");
    var button = byId("create-game-button");
    var name = String(field.value || "").trim();
    if (!name || name.length > 120) {
      output.textContent = "Enter a campaign name from 1 to 120 characters.";
      field.focus();
      return;
    }
    button.disabled = true;
    output.textContent = "Creating a separate empty save…";
    if (!pendingNewGameRequestId) {
      pendingNewGameRequestId = "new:" + (
        window.crypto && typeof window.crypto.randomUUID === "function"
          ? window.crypto.randomUUID()
          : Date.now().toString(36) + ":" + Math.random().toString(36).slice(2)
      );
    }
    try {
      var result = await campaignAction("create", { display_name: name, request_id: pendingNewGameRequestId });
      if (!result || !result.ok) {
        output.textContent = "The new game could not be created. Existing saves were not changed.";
        return;
      }
      resetProjectionOrdering();
      pendingNewGameRequestId = null;
      field.value = "New Adventure";
      closeOverlay("new-game-dialog", false);
      await refresh();
      showNotice("New game selected. Press Create World in ChatGPT and describe the world and character you want.");
    } catch (_error) {
      output.textContent = "The new game could not be created. Existing saves were not changed.";
    } finally {
      button.disabled = false;
    }
  }

  function renderAttention(data) {
    var connection = safeObject(data.connection);
    var reimportRequired = connection.action_reimport_required === true;
    byId("reimport-banner").hidden = !reimportRequired;

    var banner = byId("attention-banner");
    var states = safeObject(data.states);
    var summary = safeObject(data.notification_summary);
    var title = "";
    var message = "";
    if (states.engine && states.engine !== "READY") {
      title = "Local campaign unavailable";
      message = "The companion is open, but the authoritative campaign did not answer.";
    } else if (summary.tier === "critical") {
      title = "Critical world attention";
      message = String(summary.critical || 1) + " player-visible issue" + (summary.critical === 1 ? "" : "s") + " need review.";
    } else if (summary.tier === "warning") {
      title = "World attention";
      message = String(summary.warning || 1) + " player-visible warning" + (summary.warning === 1 ? "" : "s") + " need review.";
    }
    banner.hidden = !title;
    byId("attention-title").textContent = title;
    byId("attention-message").textContent = message;
  }

  function renderConnection(data) {
    var connection = safeObject(data.connection);
    var status = String(connection.status || "NOT_CONFIGURED");
    var ready = status === "READY";
    var complete = gptSetupComplete(data);
    var updateRequired = connection.action_reimport_required === true;
    byId("settings-gpt-status").textContent = updateRequired ? "Update required" : complete ? "Set up" : "Not set up";
    byId("settings-gpt-setup").textContent = complete ? "Update" : "Set up";
    byId("gpt-setup-state").textContent = updateRequired ? "Update required" : complete ? "Setup saved" : ready ? "Ready to build" : "Setup required";
    byId("setup-link-state").textContent = ready
      ? "Secure World Engine link ready."
      : status === "NOT_CONFIGURED" ? "Prepare the secure World Engine link before configuring your GPT." : "World Engine couldn’t prepare the secure link. Try again.";
    var prepare = byId("prepare-gpt-link");
    prepare.textContent = ready ? "Prepared" : status === "NOT_CONFIGURED" ? "Prepare" : "Try again";
    prepare.disabled = ready;
    byId("open-gpt-builder").disabled = !ready;
    document.querySelectorAll("#gpt-setup-dialog [data-connection-action]").forEach(function (button) {
      if (button.dataset.connectionAction !== "diagnose") { button.disabled = !ready; }
    });
    byId("gpt-confirm-label").textContent = updateRequired
      ? "I pasted the new schema into my saved GPT and clicked Update."
      : "I pasted A, B, and C into GPT Builder and saved the GPT.";
    byId("save-play-chatgpt").textContent = updateRequired ? "Save update & play" : "Save & play in ChatGPT";
    byId("play-chatgpt-button").dataset.setupComplete = complete && !updateRequired ? "true" : "false";
    syncGptSetup();
  }

  function gptSetupComplete(data) {
    var payload = safeObject(data || latest);
    var connection = safeObject(payload.connection);
    var setup = safeObject(payload.gpt_setup);
    var bootSetup = safeObject(bootstrapState.gpt_setup);
    return gptEntrySaved || connection.gpt_setup_complete === true || connection.has_gpt_entry_url === true ||
      payload.gpt_setup_complete === true || payload.has_gpt_entry_url === true || setup.complete === true ||
      bootstrapState.gpt_setup_complete === true || bootstrapState.has_gpt_entry_url === true || bootSetup.complete === true;
  }

  function validGptEntry(value) {
    return /^https:\/\/chatgpt\.com\/g\/g-[A-Za-z0-9-]+(?:[/?#].*)?$/.test(String(value || "").trim());
  }

  function syncGptSetup() {
    var connection = safeObject(safeObject(latest).connection);
    var ready = String(connection.status || "") === "READY";
    var hasEntry = gptSetupComplete(latest);
    var value = byId("gpt-entry-url").value;
    var valid = !value ? hasEntry : validGptEntry(value);
    byId("gpt-entry-url").setAttribute("aria-invalid", value && !valid ? "true" : "false");
    byId("save-play-chatgpt").disabled = !(ready && valid && byId("gpt-setup-confirm").checked);
  }

  async function copyChoice(text, button) {
    var original = button.textContent;
    var value = String(text);
    try {
      if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
        await navigator.clipboard.writeText(value);
      } else {
        var fallback = node("textarea");
        fallback.value = value;
        fallback.setAttribute("aria-hidden", "true");
        fallback.style.position = "fixed";
        fallback.style.opacity = "0";
        document.body.appendChild(fallback);
        fallback.focus();
        fallback.select();
        var copied = typeof document.execCommand === "function" && document.execCommand("copy");
        fallback.remove();
        if (!copied) { throw new Error("Clipboard unavailable"); }
      }
      button.textContent = "Copied response";
    } catch (_error) {
      button.textContent = "Copy unavailable";
    }
    window.setTimeout(function () { button.textContent = original; }, 1200);
  }

  function renderChoices(data) {
    var root = byId("response-tools");
    clear(root);
    var choices = safeArray(safeObject(data.presentation).choices);
    if (!choices.length) {
      root.appendChild(node("span", "muted", "No accepted response choices."));
      return;
    }
    root.appendChild(node("strong", "", "Copy a response"));
    choices.forEach(function (choice, index) {
      var button = node("button", "choice-button");
      button.type = "button";
      button.append(node("span", "", String(index + 1)), document.createTextNode(String(choice)));
      button.addEventListener("click", function () { copyChoice(choice, button); });
      root.appendChild(button);
    });
  }

  function renderSession(data) {
    var root = byId("session-feed");
    clear(root);
    var presentation = safeObject(data.presentation);
    var history = safeArray(safeObject(data.journal).presentations).slice(0, 8).reverse();
    if (!history.length && presentation.narration) {
      history = [{
        id: presentation.presentation_id,
        title: "Accepted presentation",
        narration: presentation.narration,
        accepted_at: "",
        world_time: ""
      }];
    }
    if (!history.length) {
      root.appendChild(emptyState("Your story begins here", safeObject(data.save_slot).slot_id
        ? "Continue in ChatGPT to create or resume this world."
        : "Choose New Game, name your adventure, then continue in ChatGPT."));
      return;
    }
    history.forEach(function (entry, index) {
      var article = node("article", "session-entry" + (index === history.length - 1 ? " current" : ""));
      var header = node("header");
      header.append(
        node("strong", "", shortText(entry.title || entry.id || "Accepted presentation", 120)),
        node("span", "", formatWorldTime(entry.world_time || entry.accepted_at || ""))
      );
      article.append(header, node("p", "narration", shortText(entry.narration, 2000)));
      root.appendChild(article);
    });
  }

  function renderCombat(data) {
    var shell = byId("combat-context");
    var root = byId("combat-content");
    clear(root);
    var combat = data.combat;
    shell.hidden = !combat;
    if (!combat) { return; }
    var summary = node("div", "card-grid");
    summary.append(
      dataCard("Round", [String(combat.round)]),
      dataCard("Location", [String(combat.location_id || "Unknown")]),
      dataCard("Combatants", [String(safeArray(combat.participants).length)])
    );
    root.appendChild(summary);
    var list = node("div", "initiative-list");
    safeArray(combat.participants).forEach(function (actor, index) {
      var row = node("div", "initiative-row" + (index === combat.turn_index ? " current" : ""));
      row.append(node("strong", "", (index + 1) + ". " + actor.name), node("span", "muted", actor.is_player ? "You" : actor.status));
      list.appendChild(row);
    });
    root.append(sectionTitle("Initiative"), list);
  }

  function renderContext(data) {
    var root = byId("context-content");
    clear(root);
    var locationSection = node("section", "context-section");
    locationSection.appendChild(node("h3", "", "Current place"));
    if (data.location) {
      locationSection.append(
        node("strong", "", data.location.name),
        node("p", "muted", data.location.region || "Region unknown"),
        node("p", "", shortText(data.location.description || "", 260))
      );
    } else {
      locationSection.appendChild(node("p", "muted", "Not set."));
    }
    var locationActions = node("div", "context-actions");
    var mapButton = node("button", "quiet-button", "Open map");
    mapButton.type = "button";
    mapButton.addEventListener("click", function () { openOverlay("map-dialog", mapButton); });
    locationActions.appendChild(mapButton);
    locationSection.appendChild(locationActions);
    root.appendChild(locationSection);

    var peopleSection = node("section", "context-section");
    peopleSection.appendChild(node("h3", "", "People here"));
    safeArray(data.known_npcs).slice(0, 6).forEach(function (npc) {
      var person = node("div", "context-person");
      person.append(node("strong", "", npc.name), node("span", "", npc.faction_id || "Independent"));
      peopleSection.appendChild(person);
    });
    if (peopleSection.childNodes.length === 1) { peopleSection.appendChild(node("p", "muted", "No player-visible people.")); }
    root.appendChild(peopleSection);

    var questSection = node("section", "context-section");
    questSection.appendChild(node("h3", "", "Active quests"));
    safeArray(data.quests).filter(function (quest) { return quest.status === "active"; }).slice(0, 6).forEach(function (quest) {
      var item = node("div", "context-quest");
      item.append(node("strong", "", quest.title), node("span", "", quest.status));
      questSection.appendChild(item);
    });
    if (questSection.childNodes.length === 1) { questSection.appendChild(node("p", "muted", "No active quests.")); }
    var journalButton = node("button", "quiet-button", "Open journal");
    journalButton.type = "button";
    journalButton.addEventListener("click", function () { openOverlay("journal-dialog", journalButton); });
    var questActions = node("div", "context-actions");
    questActions.appendChild(journalButton);
    questSection.appendChild(questActions);
    root.appendChild(questSection);
  }

  function announceChanges(data) {
    var presentation = safeObject(data.presentation);
    var presentationId = String(presentation.presentation_id || "");
    if (lastPresentationId !== null && presentationId && presentationId !== lastPresentationId) {
      byId("session-announcer").textContent = "A new accepted presentation is available.";
    }
    lastPresentationId = presentationId;
    var combat = data.combat;
    var combatKey = combat ? [combat.id || "", combat.round || 0, combat.turn_index || 0].join("|") : "";
    if (lastCombatKey !== null && combatKey && combatKey !== lastCombatKey) {
      byId("session-announcer").textContent = "Combat state updated.";
    }
    lastCombatKey = combatKey;
  }

  function inventoryLabel(item) {
    if (typeof item === "string") { return item; }
    item = safeObject(item);
    var label = item.name || item.item_id || item.id || "Item";
    if (item.qty !== undefined) { label += " × " + item.qty; }
    return String(label);
  }

  function renderCharacter(data) {
    var root = byId("character-dialog-content");
    clear(root);
    var player = data.player;
    if (!player) {
      root.appendChild(emptyState("No character sheet", "Use Play in ChatGPT and ask ChatGPT to create your campaign."));
      return;
    }
    var stats = node("div", "card-grid");
    [["Level", player.level], ["Hit points", player.hp + " / " + player.max_hp], ["Armor class", player.ac], ["Proficiency", "+" + player.proficiency_bonus]].forEach(function (entry) {
      var card = dataCard(entry[0], []);
      card.appendChild(node("span", "stat-value", entry[1]));
      if (entry[0] === "Hit points") {
        var meter = node("div", "meter");
        var fill = node("span");
        fill.style.width = Math.max(0, Math.min(100, (player.hp / Math.max(1, player.max_hp)) * 100)) + "%";
        meter.appendChild(fill);
        card.appendChild(meter);
      }
      stats.appendChild(card);
    });
    root.append(stats, sectionTitle("Abilities"));
    var abilities = node("div", "card-grid");
    Object.keys(safeObject(player.abilities)).sort().forEach(function (key) {
      abilities.appendChild(dataCard(key.toUpperCase(), [String(player.abilities[key])]));
    });
    root.append(abilities, sectionTitle("Inventory"));
    var inventory = node("div", "tag-row");
    safeArray(data.inventory).forEach(function (item) { inventory.appendChild(node("span", "tag", inventoryLabel(item))); });
    if (!inventory.childNodes.length) { inventory.appendChild(node("span", "muted", "Inventory is empty.")); }
    root.append(inventory);
    var gear = safeObject(player.equipment);
    var equipment = node("div", "tag-row");
    safeArray(gear.units).forEach(function (item) {
      var details = String(item.name || "Item") + (item.maintenance_locked ? " (at service)" : (item.equipped ? " (equipped)" : " (carried)"));
      if (item.charges_remaining !== null && item.charges_remaining !== undefined) { details += " · charges " + numberText(item.charges_remaining); }
      if (item.durability_remaining !== null && item.durability_remaining !== undefined) { details += " · condition " + numberText(item.durability_remaining); }
      equipment.appendChild(node("span", "tag", details));
    });
    if (equipment.childNodes.length) {
      root.append(sectionTitle("Equipment"), equipment, node("p", "muted", "Ask ChatGPT to inspect, equip, use, repair, or recharge your items. Only engine-defined options are available."));
    }
    var maintenance = safeObject(gear.maintenance);
    var jobs = node("div", "tag-row");
    safeArray(maintenance.jobs).forEach(function (job) {
      var label = String(job.action || "Item service") + " · " + String(job.status || "pending");
      if (job.due_world_time) { label += " · due " + formatWorldTime(job.due_world_time); }
      jobs.appendChild(node("span", "tag", label));
    });
    if (jobs.childNodes.length) {
      root.append(sectionTitle("Item services"), jobs, node("p", "muted", "Service work follows game time. You can keep playing; ask ChatGPT to resume or cancel an interrupted job."));
    }
    root.append(sectionTitle("Balances"));
    var balances = node("div", "tag-row");
    safeArray(data.balances).forEach(function (balance) {
      balances.appendChild(node("span", "tag", numberText(balance.amount) + " " + String(balance.currency_key || "")));
    });
    if (!balances.childNodes.length) { balances.appendChild(node("span", "muted", "No currency ledger entries.")); }
    root.append(balances, sectionTitle("Conditions"));
    var conditions = node("div", "tag-row");
    safeArray(player.conditions).forEach(function (condition) { conditions.appendChild(node("span", "tag", String(condition))); });
    if (!conditions.childNodes.length) { conditions.appendChild(node("span", "muted", "No active conditions.")); }
    root.appendChild(conditions);
  }

  function renderJournal(data) {
    var root = byId("journal-dialog-content");
    clear(root);
    root.appendChild(sectionTitle("Executable quests"));
    var quests = node("div", "card-grid");
    safeArray(data.executable_quests || data.quests).forEach(function (quest) {
      var lines = safeArray(quest.objectives).map(function (objective) { return objective.text; });
      var activeNodes = safeArray(quest.nodes).filter(function (item) { return item.status === "active"; });
      if (activeNodes.length) { lines.push(activeNodes.length + " active executable step" + (activeNodes.length === 1 ? "" : "s")); }
      quests.appendChild(dataCard(quest.title, lines));
    });
    if (!quests.childNodes.length) { quests.appendChild(emptyState("No visible quests", "Private narrative constraints and unrevealed facts never appear here.")); }
    root.appendChild(quests);

    root.appendChild(sectionTitle("Incident journal"));
    var incidents = node("div", "card-grid");
    safeArray(safeObject(data.journal).incidents).forEach(function (incident) {
      incidents.appendChild(dataCard(String(incident.definition_id || incident.id || "Incident"), [
        String(incident.category || "world") + " · " + String(incident.status || "unknown"),
        formatWorldTime(incident.selected_world_time || "Time unknown")
      ]));
    });
    if (!incidents.childNodes.length) { incidents.appendChild(node("p", "muted", "No player-visible incidents are recorded.")); }
    root.appendChild(incidents);

    root.appendChild(sectionTitle("Chronicle"));
    var chronicle = node("div", "card-grid");
    safeArray(safeObject(data.journal).presentations).forEach(function (entry) {
      var title = shortText(entry.title || entry.id || "Accepted presentation", 120);
      var when = formatWorldTime(entry.world_time || entry.accepted_at || "Time unknown");
      var narration = shortText(entry.narration, 600);
      var lines = [when];
      if (narration) { lines.push(narration); }
      chronicle.appendChild(dataCard(title, lines));
    });
    if (!chronicle.childNodes.length) { chronicle.appendChild(node("p", "muted", "No accepted presentation history is available.")); }
    root.appendChild(chronicle);

    root.appendChild(sectionTitle("Available world actions"));
    var affordances = node("div", "card-grid");
    safeArray(safeObject(data.agency).available_affordances).forEach(function (item) {
      affordances.appendChild(dataCard(String(item.id || "Action"), [
        "Operator: " + String(item.operator_id || "unknown"),
        item.location_id ? "Location: " + item.location_id : "World scope"
      ]));
    });
    if (!affordances.childNodes.length) { affordances.appendChild(node("p", "muted", "No public executable affordances are currently available.")); }
    root.appendChild(affordances);

    root.appendChild(sectionTitle("Known relationships"));
    var relations = node("div", "card-grid");
    safeArray(data.known_relationships).forEach(function (relation) {
      relations.appendChild(dataCard(relation.source_id + " → " + relation.target_id, [
        "Trust: " + relation.trust, "Respect: " + relation.respect, "Affection: " + relation.affection
      ]));
    });
    if (!relations.childNodes.length) { relations.appendChild(node("p", "muted", "No player-bound relationships are recorded.")); }
    root.appendChild(relations);
  }

  function stableHue(text) {
    var hash = 0;
    var source = String(text || "world-engine");
    for (var i = 0; i < source.length; i += 1) { hash = (hash * 31 + source.charCodeAt(i)) % 360; }
    return hash;
  }

  function mulberry32(seed) {
    var a = seed >>> 0;
    return function () {
      a = (a + 0x6D2B79F5) >>> 0;
      var t0 = Math.imul(a ^ (a >>> 15), a | 1);
      t0 ^= t0 + Math.imul(t0 ^ (t0 >>> 7), t0 | 61);
      return ((t0 ^ (t0 >>> 14)) >>> 0) / 4294967296;
    };
  }

  /* Decorative cartography only. The seeded contours and colour washes are
     never read back as state and never assert rivers, roads, borders, coasts,
     biomes, or any other geography absent from the public projection. */
  function drawMapTerrain(canvas, data, locations, px, py) {
    var dpr = Math.max(1, Math.min(2, Number(window.devicePixelRatio) || 1));
    var W = 900;
    var H = 520;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    var g = canvas.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    var seed = Number(data.terrain_seed) || 1;
    var rand = mulberry32(seed ^ 0xA511E9B3);

    var base = g.createLinearGradient(0, 0, W, H);
    base.addColorStop(0, "#1a2423");
    base.addColorStop(.5, "#26302a");
    base.addColorStop(1, "#151c1c");
    g.fillStyle = base;
    g.fillRect(0, 0, W, H);

    for (var wash = 0; wash < 28; wash += 1) {
      var cx = rand() * W;
      var cy = rand() * H;
      var radius = 55 + rand() * 170;
      var shade = Math.floor(22 + rand() * 34);
      var glow = g.createRadialGradient(cx, cy, 0, cx, cy, radius);
      glow.addColorStop(0, "rgba(" + shade + "," + (shade + 18) + "," + (shade + 9) + ",0.18)");
      glow.addColorStop(1, "rgba(0,0,0,0)");
      g.fillStyle = glow;
      g.fillRect(cx - radius, cy - radius, radius * 2, radius * 2);
    }

    locations.forEach(function (place) {
      var hue = stableHue(place.region || place.id);
      var radius = 75 + rand() * 45;
      var field = g.createRadialGradient(px(place.x), py(place.y), 0, px(place.x), py(place.y), radius);
      field.addColorStop(0, "hsla(" + hue + ",32%,58%,0.13)");
      field.addColorStop(1, "hsla(" + hue + ",32%,25%,0)");
      g.fillStyle = field;
      g.fillRect(px(place.x) - radius, py(place.y) - radius, radius * 2, radius * 2);
    });

    g.lineWidth = 1;
    for (var contour = 0; contour < 18; contour += 1) {
      var yBase = 20 + contour * 30 + rand() * 12;
      var phase = rand() * Math.PI * 2;
      g.strokeStyle = contour % 4 === 0 ? "rgba(230,224,193,0.16)" : "rgba(230,224,193,0.075)";
      g.beginPath();
      for (var x = 0; x <= W; x += 6) {
        var y = yBase + Math.sin(x * .012 + phase) * 10 + Math.sin(x * .031 + phase * 1.7) * 4;
        if (x === 0) { g.moveTo(x, y); } else { g.lineTo(x, y); }
      }
      g.stroke();
    }

    g.fillStyle = "rgba(236,226,190,0.05)";
    for (var grain = 0; grain < 1400; grain += 1) { g.fillRect(rand() * W, rand() * H, 1, 1); }
    var vignette = g.createRadialGradient(W / 2, H / 2, H * .15, W / 2, H / 2, W * .65);
    vignette.addColorStop(0, "rgba(0,0,0,0)");
    vignette.addColorStop(1, "rgba(0,0,0,.58)");
    g.fillStyle = vignette;
    g.fillRect(0, 0, W, H);
  }

  /* WESPACE-1.0 is deliberately an image-only boundary. SVG is supplied by
     the engine as an already-projected, player-safe artifact. It is never
     parsed or injected into the Companion DOM; an <img> gives it no DOM
     privileges and prevents a map pack from becoming executable UI. */
  function spatialSvgSource(value) {
    var map = safeObject(value);
    var supplied = String(map.svg_data_url || "").trim();
    if (/^data:image\/svg\+xml(?:;[^,]*)?,/i.test(supplied)) { return supplied; }
    var text = String(map.svg_text || "");
    if (!text) { return ""; }
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(text);
  }

  function spatialMapPayload(data) {
    var world = safeObject(safeObject(data).world_map);
    var candidates = [safeObject(world.spatial), safeObject(safeObject(data).spatial_map)];
    for (var index = 0; index < candidates.length; index += 1) {
      var candidate = candidates[index];
      var contract = String(candidate.contract || candidate.schema || "");
      if (contract === "WESPACE-1.0" && spatialSvgSource(candidate.regional)) { return candidate; }
    }
    return null;
  }

  function spatialLocations(spatial, world) {
    var regional = safeObject(spatial.regional);
    var candidates = [regional.locations, regional.places, spatial.locations, safeObject(world).locations];
    for (var index = 0; index < candidates.length; index += 1) {
      var values = safeArray(candidates[index]).filter(function (place) {
        return safeObject(place).id !== undefined && safeObject(place).id !== null;
      });
      if (values.length) { return values; }
    }
    return [];
  }

  function spatialLocalForSelection(spatial, selectedId) {
    var local = safeObject(spatial.selected_local);
    if (!spatialSvgSource(local)) { return null; }
    if (local.location_id !== undefined && String(local.location_id) !== String(selectedId)) { return null; }
    return local;
  }

  function spatialMapDetails(map, level) {
    var details = [];
    if (level === "local") {
      if (Number.isFinite(Number(map.width_m)) && Number.isFinite(Number(map.height_m))) {
        details.push("Extent: " + numberText(map.width_m) + " m × " + numberText(map.height_m) + " m");
      }
      if (Number.isFinite(Number(map.meters_per_unit))) {
        details.push("Scale: " + numberText(map.meters_per_unit) + " m/unit");
      }
    } else {
      if (map.extent !== undefined && map.extent !== null && String(map.extent).trim()) {
        details.push("Extent: " + String(map.extent));
      }
      if (map.unit !== undefined && map.unit !== null && String(map.unit).trim()) {
        details.push("Scale unit: " + String(map.unit));
      }
      if (Number.isFinite(Number(map.width)) && Number.isFinite(Number(map.height))) {
        details.push("Canvas: " + numberText(map.width) + " × " + numberText(map.height));
      }
    }
    if (map.provenance !== undefined && map.provenance !== null && String(map.provenance).trim()) {
      details.push("Provenance: " + String(map.provenance));
    }
    return details;
  }

  function renderAuthoritativeMap(data, spatial) {
    var root = byId("map-dialog-content");
    var world = safeObject(data.world_map);
    var locations = spatialLocations(spatial, world);
    var knownIds = locations.map(function (place) { return String(place.id); });
    if (knownIds.indexOf(String(mapView.selectedId)) === -1) {
      mapView.selectedId = String(world.current_location_id || locations[0] && locations[0].id || "");
    }
    var regional = safeObject(spatial.regional);
    var selectedLocal = spatialLocalForSelection(spatial, mapView.selectedId);
    if (mapView.authoritativeLevel === "local" && !selectedLocal) { mapView.authoritativeLevel = "regional"; }

    var controls = node("div", "spatial-map-controls");
    controls.setAttribute("role", "group");
    controls.setAttribute("aria-label", "Authoritative map scale");
    function mapLevelButton(level, label) {
      var button = node("button", "map-location-button", label);
      button.type = "button";
      button.setAttribute("aria-pressed", String(mapView.authoritativeLevel === level));
      button.addEventListener("click", function () {
        mapView.authoritativeLevel = level;
        renderMap(data);
      });
      return button;
    }
    controls.appendChild(mapLevelButton("regional", "Regional map"));
    if (selectedLocal) { controls.appendChild(mapLevelButton("local", "Current local map")); }
    root.appendChild(controls);

    var activeMap = mapView.authoritativeLevel === "local" ? selectedLocal : regional;
    var level = mapView.authoritativeLevel;
    var frame = node("figure", "authoritative-map-frame");
    var image = node("img", "authoritative-map-image");
    image.src = spatialSvgSource(activeMap);
    image.alt = level === "local"
      ? "Authoritative local map of " + String(activeMap.name || "the current location")
      : "Authoritative regional map";
    image.setAttribute("data-map-contract", "WESPACE-1.0");
    frame.appendChild(image);
    var caption = node("figcaption", "fine-print");
    caption.textContent = spatialMapDetails(activeMap, level).join(" · ") || "Authoritative map supplied by the World Engine.";
    frame.appendChild(caption);
    root.appendChild(frame);

    var locationList = node("div", "map-location-list");
    locationList.setAttribute("aria-label", "Player-known locations");
    locations.forEach(function (place) {
      var button = node("button", "map-location-button", String(place.name || "Known location"));
      button.type = "button";
      button.setAttribute("aria-pressed", String(place.id) === mapView.selectedId ? "true" : "false");
      button.addEventListener("click", function () {
        mapView.selectedId = String(place.id);
        mapView.authoritativeLevel = "regional";
        renderMap(data);
      });
      locationList.appendChild(button);
    });
    if (locations.length) {
      root.appendChild(locationList);
    } else {
      root.appendChild(node("p", "fine-print", "No player-known location list was supplied with this map."));
    }
  }

  function renderMap(data) {
    var root = byId("map-dialog-content");
    clear(root);
    var world = safeObject(data.world_map);
    var spatial = spatialMapPayload(data);
    if (spatial) {
      renderAuthoritativeMap(data, spatial);
      return;
    }
    var locations = safeArray(world.locations);
    if (!locations.length) {
      root.appendChild(emptyState("No player-known map", "Only current and explicitly public-map locations can appear."));
      return;
    }
    var knownIds = locations.map(function (place) { return String(place.id); });
    if (knownIds.indexOf(String(mapView.selectedId)) === -1) {
      mapView.selectedId = String(world.current_location_id || locations[0].id);
    }
    var xs = locations.map(function (place) { return Number(place.x || 0); });
    var ys = locations.map(function (place) { return Number(place.y || 0); });
    var minX = Math.min.apply(null, xs);
    var maxX = Math.max.apply(null, xs);
    var minY = Math.min.apply(null, ys);
    var maxY = Math.max.apply(null, ys);
    function px(value) { return 70 + ((Number(value || 0) - minX) / Math.max(1, maxX - minX)) * 760; }
    function py(value) { return 70 + ((Number(value || 0) - minY) / Math.max(1, maxY - minY)) * 370; }

    var stack = node("div", "map-stack");
    var canvas = node("canvas", "map-art");
    canvas.setAttribute("aria-hidden", "true");
    drawMapTerrain(canvas, data, locations, px, py);
    stack.appendChild(canvas);

    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "world-map");
    svg.setAttribute("viewBox", "0 0 900 520");
    svg.setAttribute("role", "group");
    svg.setAttribute("aria-label", "Map of player-known locations. Use the location list after the map for keyboard selection.");
    svg.setAttribute("tabindex", "0");
    var viewport = document.createElementNS("http://www.w3.org/2000/svg", "g");
    viewport.setAttribute("class", "map-viewport");
    function applyMapView() {
      viewport.setAttribute("transform", "translate(" + mapView.x + " " + mapView.y + ") scale(" + mapView.scale + ")");
    }
    var indexed = {};
    locations.forEach(function (place) { indexed[String(place.id)] = place; });
    safeArray(world.links).forEach(function (link) {
      if (!indexed[String(link.from_id)] || !indexed[String(link.to_id)]) { return; }
      var line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      line.setAttribute("class", "map-link");
      line.setAttribute("x1", px(indexed[String(link.from_id)].x));
      line.setAttribute("y1", py(indexed[String(link.from_id)].y));
      line.setAttribute("x2", px(indexed[String(link.to_id)].x));
      line.setAttribute("y2", py(indexed[String(link.to_id)].y));
      viewport.appendChild(line);
    });

    var selectedDetail = node("div", "map-selection");
    var mapNodes = {};
    function selectLocation(place, focusMap) {
      mapView.selectedId = String(place.id);
      locations.forEach(function (candidate) {
        var selected = String(candidate.id) === mapView.selectedId;
        var marker = mapNodes[String(candidate.id)];
        if (marker) {
          marker.classList.toggle("selected", selected);
          marker.setAttribute("aria-pressed", selected ? "true" : "false");
        }
      });
      clear(selectedDetail);
      selectedDetail.append(node("strong", "", String(place.name || "Known location")), node("span", "muted", String(place.region || "Public-map location")));
      if (focusMap) { svg.focus(); }
    }

    locations.forEach(function (place) {
      var circle = document.createElementNS("http://www.w3.org/2000/svg", "circle");
      var selected = String(place.id) === mapView.selectedId;
      circle.setAttribute("class", "map-node" + (place.id === world.current_location_id ? " current" : "") + (selected ? " selected" : ""));
      circle.setAttribute("cx", px(place.x));
      circle.setAttribute("cy", py(place.y));
      circle.setAttribute("r", place.id === world.current_location_id ? "11" : "8");
      circle.setAttribute("role", "button");
      circle.setAttribute("tabindex", "0");
      circle.setAttribute("aria-label", "Select " + String(place.name || "known location"));
      circle.setAttribute("aria-pressed", selected ? "true" : "false");
      circle.addEventListener("click", function () { selectLocation(place, false); });
      circle.addEventListener("keydown", function (event) {
        if (event.key === "Enter" || event.key === " ") { event.preventDefault(); selectLocation(place, false); }
      });
      mapNodes[String(place.id)] = circle;
      var label = document.createElementNS("http://www.w3.org/2000/svg", "text");
      label.setAttribute("class", "map-label");
      label.setAttribute("x", px(place.x) + 14);
      label.setAttribute("y", py(place.y) + 5);
      label.setAttribute("aria-hidden", "true");
      label.textContent = place.name;
      viewport.append(circle, label);
    });
    applyMapView();
    svg.appendChild(viewport);
    stack.appendChild(svg);
    root.appendChild(stack);

    var dragging = null;
    svg.addEventListener("pointerdown", function (event) {
      if (event.target && event.target.classList && event.target.classList.contains("map-node")) { return; }
      dragging = { x: event.clientX, y: event.clientY, originX: mapView.x, originY: mapView.y };
      svg.setPointerCapture(event.pointerId);
    });
    svg.addEventListener("pointermove", function (event) {
      if (!dragging) { return; }
      var box = svg.getBoundingClientRect();
      mapView.x = dragging.originX + ((event.clientX - dragging.x) * 900 / Math.max(1, box.width));
      mapView.y = dragging.originY + ((event.clientY - dragging.y) * 520 / Math.max(1, box.height));
      applyMapView();
    });
    function stopDragging(event) {
      if (dragging && svg.hasPointerCapture(event.pointerId)) { svg.releasePointerCapture(event.pointerId); }
      dragging = null;
    }
    svg.addEventListener("pointerup", stopDragging);
    svg.addEventListener("pointercancel", stopDragging);
    svg.addEventListener("wheel", function (event) {
      event.preventDefault();
      var nextScale = Math.max(.65, Math.min(2.5, mapView.scale * (event.deltaY < 0 ? 1.12 : .89)));
      if (nextScale !== mapView.scale) { mapView.scale = nextScale; applyMapView(); }
    }, { passive: false });

    root.appendChild(node("p", "fine-print", "Decorative contours are seeded locally. Only labelled locations and links are authoritative."));
    var locationList = node("div", "map-location-list");
    locationList.setAttribute("aria-label", "Known locations");
    locations.forEach(function (place) {
      var button = node("button", "map-location-button", String(place.name || "Known location"));
      button.type = "button";
      button.setAttribute("aria-pressed", String(place.id) === mapView.selectedId ? "true" : "false");
      button.addEventListener("click", function () {
        locationList.querySelectorAll("button").forEach(function (candidate) { candidate.setAttribute("aria-pressed", "false"); });
        button.setAttribute("aria-pressed", "true");
        selectLocation(place, true);
      });
      locationList.appendChild(button);
    });
    root.append(locationList, selectedDetail);
    selectLocation(indexed[mapView.selectedId], false);
  }

  function weatherCondition(value) {
    var candidate = value;
    if (Array.isArray(candidate)) { candidate = candidate[0]; }
    if (candidate && typeof candidate === "object") {
      candidate = candidate.condition || candidate.weather || candidate.type || "";
    }
    return String(candidate || "");
  }
  function worldHour(value) {
    var iso = /T(\d{2}):/.exec(String(value || ""));
    if (iso) { return Number(iso[1]); }
    var loose = /(\d{1,2}):(\d{2})/.exec(String(value || ""));
    return loose ? Number(loose[1]) : 12;
  }
  function setAccent(data) {
    var location = safeObject(data.location);
    var campaign = safeObject(data.campaign);
    var weather = weatherCondition(campaign.weather || safeObject(data.environment).weather).toLowerCase();
    var hour = worldHour(campaign.world_time);
    var hue = stableHue(location.id || data.campaign_id || "world-engine");
    var warm = (hour >= 5 && hour < 8) || (hour >= 17 && hour < 21);
    var night = hour < 5 || hour >= 21;
    if (warm) { hue = 20 + (hue % 50); } else if (night) { hue = 200 + (hue % 60); }
    var saturation = /storm/.test(weather) ? 14 : (/rain|fog/.test(weather) ? 22 : 40);
    var lightness = /snow/.test(weather) ? 76 : (night ? 58 : 66);
    var style = document.documentElement.style;
    style.setProperty("--accent", "hsl(" + hue + " " + saturation + "% " + lightness + "%)");
    style.setProperty("--accent-dim", "hsl(" + hue + " " + Math.round(saturation * .6) + "% " + Math.round(lightness * .42) + "%)");
    style.setProperty("--accent-wash", "hsl(" + hue + " " + saturation + "% " + lightness + "% / 12%)");
  }

  function drawSceneArt(data) {
    var canvas = byId("scene-canvas");
    var box = canvas.getBoundingClientRect();
    canvas.width = Math.max(320, Math.floor(box.width));
    canvas.height = Math.max(120, Math.floor(box.height));
    var g = canvas.getContext("2d");
    var W = canvas.width;
    var H = canvas.height;
    var campaign = safeObject(data.campaign);
    var location = safeObject(data.location);
    var weather = weatherCondition(campaign.weather || safeObject(data.environment).weather).toLowerCase();
    var hour = worldHour(campaign.world_time);
    var night = hour < 5 || hour >= 21;
    var seed = Number(data.terrain_seed) || 1;
    var key = String(location.id || "nowhere") + "|" + weather;
    for (var k = 0; k < key.length; k += 1) { seed = (Math.imul(seed, 131) + key.charCodeAt(k)) >>> 0; }
    var rand = mulberry32(seed || 1);
    var top = night ? "#080a14" : "#33465c";
    var bottom = night ? "#141a2c" : "#7d90a0";
    if (hour < 8 && !night) { top = "#241f38"; bottom = "#8a5a44"; }
    else if (hour >= 17 && !night) { top = "#26304a"; bottom = "#93613e"; }
    if (/storm/.test(weather)) { top = "#12141a"; bottom = "#2a2e36"; }
    else if (/rain/.test(weather)) { top = "#1c222a"; bottom = "#3f4852"; }
    else if (/fog/.test(weather)) { top = "#2e3130"; bottom = "#585d5b"; }
    else if (/snow/.test(weather)) { top = "#2b3542"; bottom = "#8c98a6"; }
    var sky = g.createLinearGradient(0, 0, 0, H * .8);
    sky.addColorStop(0, top);
    sky.addColorStop(1, bottom);
    g.fillStyle = sky;
    g.fillRect(0, 0, W, H);
    if (!/fog|storm/.test(weather)) {
      g.fillStyle = night ? "#dfe6f2" : "#ffe6b0";
      g.beginPath();
      g.arc(W * (.18 + rand() * .64), H * (.16 + rand() * .2), Math.max(5, H * .05), 0, Math.PI * 2);
      g.fill();
    }
    var region = String(location.region || "").toLowerCase();
    var wooded = /forest|wood|green|vale/.test(region);
    var high = /hill|upland|mountain|peak|north/.test(region);
    var base = wooded ? [52, 80, 50] : (high ? [92, 86, 76] : [88, 106, 60]);
    var mix = night ? [16, 20, 38] : [122, 145, 168];
    var nearLine = null;
    for (var layer = 0; layer < 5; layer += 1) {
      var depth = layer / 4;
      var yBase = H * (.5 + depth * .3);
      var amp = H * (.115 - .019 * layer) * (high ? 1.6 : 1);
      var phase = rand() * 100;
      var wash = (1 - depth) * .66;
      var color = base.map(function (channel, index) {
        return Math.max(6, Math.min(240, Math.round(channel * (.28 + .78 * depth) * (1 - wash) + mix[index] * wash)));
      });
      g.fillStyle = "rgb(" + color.join(",") + ")";
      g.beginPath();
      g.moveTo(0, H);
      var line = [];
      for (var x = 0; x <= W; x += 3) {
        var y = yBase - (Math.sin(x * .0075 + phase) * .6 + Math.sin(x * .021 + phase * 1.7) * .4) * amp;
        line.push(y);
        g.lineTo(x, y);
      }
      g.lineTo(W, H);
      g.closePath();
      g.fill();
      nearLine = line;
    }
    g.fillStyle = "rgba(8,10,12,.75)";
    g.beginPath();
    g.moveTo(0, H);
    for (var gx = 0; gx <= W; gx += 4) { g.lineTo(gx, H * .88 + Math.sin(gx * .03 + seed) * 3); }
    g.lineTo(W, H);
    g.closePath();
    g.fill();
    if (nearLine) {
      g.fillStyle = "rgba(7,12,10,.74)";
      for (var t = 0; t < Math.floor(W / 30); t += 1) {
        var idx = Math.floor(rand() * (nearLine.length - 1));
        var tx = idx * 3;
        var ty = nearLine[idx];
        var height = 12 + rand() * 20;
        g.fillRect(tx, ty - height, 2.5, height);
        g.beginPath();
        g.moveTo(tx - 6, ty - height + 3);
        g.lineTo(tx + 1, ty - height - 10);
        g.lineTo(tx + 8, ty - height + 3);
        g.closePath();
        g.fill();
      }
    }
    if (/rain|storm/.test(weather)) {
      g.strokeStyle = "rgba(170,195,225,.34)";
      for (var rain = 0; rain < W / 3; rain += 1) {
        var rx = rand() * W;
        var ry = rand() * H;
        g.beginPath(); g.moveTo(rx, ry); g.lineTo(rx - 3, ry + 12); g.stroke();
      }
    } else if (/snow/.test(weather)) {
      g.fillStyle = "rgba(240,246,252,.8)";
      for (var snow = 0; snow < W / 4; snow += 1) { g.fillRect(rand() * W, rand() * H, 2, 2); }
    }
    if (/fog/.test(weather)) { g.fillStyle = "rgba(170,175,172,.26)"; g.fillRect(0, 0, W, H); }
    byId("scene-place").textContent = location.name || data.campaign_id || "Unplaced scene";
    byId("scene-when").textContent = [formatWorldTime(campaign.world_time), campaign.weather || ""].filter(Boolean).join(" · ");
  }

  function maybeOpenScene(data) {
    var location = safeObject(data.location);
    var key = String(location.id || "");
    if (!key || key === lastSceneKey) { return; }
    lastSceneKey = key;
    var overlay = byId("scene-open");
    byId("scene-open-title").textContent = location.name || key;
    byId("scene-open-kicker").textContent = data.combat ? "Battle" : "Arriving";
    overlay.classList.add("is-open");
    if (sceneOpenTimer) { window.clearTimeout(sceneOpenTimer); }
    sceneOpenTimer = window.setTimeout(function () { overlay.classList.remove("is-open"); }, 2400);
  }

  function render(data) {
    latest = data;
    if (window.WorldEngineAmbience && typeof window.WorldEngineAmbience.setContext === "function") {
      var environment = safeObject(data.environment);
      window.WorldEngineAmbience.setContext({
        combat: Boolean(data.combat),
        scene_type: String(data.mode || ""),
        weather: weatherCondition(environment.weather || safeObject(data.campaign).weather),
        time_of_day: String(environment.time_of_day || "")
      });
    }
    setAccent(data);
    renderHeader(data);
    renderAttention(data);
    renderConnection(data);
    renderSession(data);
    renderChoices(data);
    renderCombat(data);
    renderContext(data);
    drawSceneArt(data);
    maybeOpenScene(data);
    announceChanges(data);
    if (safeObject(data.states).engine && safeObject(data.states).engine !== "READY") {
      showNotice("The local campaign is not available yet.");
    } else if (String(data.mode || "") !== "NEW_GAME") {
      showNotice("");
    }
  }

  async function refresh() {
    if (!apiReady()) { return; }
    if (refreshInFlight) { refreshQueued = true; return; }
    refreshInFlight = true;
    requestGeneration += 1;
    var generation = requestGeneration;
    try {
      var data = await window.pywebview.api.snapshot();
      applySnapshot(data, generation);
    } catch (_error) {
      showNotice("The desktop is open, but the local engine did not answer.");
      byId("attention-title").textContent = "Local engine unavailable";
      byId("attention-message").textContent = "Retry after the authoritative engine is available.";
      byId("attention-banner").hidden = false;
    } finally {
      refreshInFlight = false;
      if (refreshQueued) { refreshQueued = false; window.setTimeout(refresh, 0); }
    }
  }

  function applySnapshot(data, generation) {
    var payload = safeObject(data);
    var schema = String(payload.schema || "");
    if (SUPPORTED_SCHEMAS.indexOf(schema) === -1) {
      showNotice("This companion does not recognise the projection format reported by the engine.");
      return;
    }
    if (generation < appliedGeneration) { return; }
    var sequence = Number(payload.projection_sequence);
    if (Number.isFinite(sequence) && appliedSequence >= 0 && sequence < appliedSequence) { return; }
    appliedGeneration = generation;
    if (Number.isFinite(sequence)) { appliedSequence = sequence; }
    render(payload);
  }

  function renderOverlay(id) {
    if (!latest) { return; }
    if (id === "map-dialog") { renderMap(latest); }
    else if (id === "character-dialog") { renderCharacter(latest); }
    else if (id === "journal-dialog") { renderJournal(latest); }
    else if (id === "campaigns-dialog") { renderCampaignList(); }
  }

  function openOverlay(id, opener) {
    var dialog = byId(id);
    if (!dialog) { return; }
    if (activeOverlay && activeOverlay !== id) { closeOverlay(activeOverlay, false); }
    activeOverlay = id;
    overlayOpener = opener || document.activeElement;
    renderOverlay(id);
    if (!dialog.open) { dialog.showModal(); }
    if (id === "gpt-setup-dialog") {
      window.setTimeout(function () { byId("gpt-setup-title").focus(); }, 0);
    }
  }

  function closeOverlay(id, restoreFocus) {
    var dialog = byId(id);
    if (dialog && dialog.open) { dialog.close(); }
    if (activeOverlay === id) { activeOverlay = null; }
    if (restoreFocus !== false && overlayOpener && typeof overlayOpener.focus === "function") { overlayOpener.focus(); }
    overlayOpener = null;
  }

  function wireDialogs() {
    document.querySelectorAll("[data-close]").forEach(function (button) {
      button.addEventListener("click", function () { closeOverlay(button.dataset.close, true); });
    });
    document.querySelectorAll("dialog").forEach(function (dialog) {
      dialog.addEventListener("cancel", function (event) {
        event.preventDefault();
        closeOverlay(dialog.id, true);
      });
      dialog.addEventListener("close", function () {
        if (activeOverlay === dialog.id) { activeOverlay = null; }
      });
    });
  }

  var CONNECTION_PROGRESS = {
    copy_gpt_instructions: "Copying the GPT instructions…",
    copy_public_url: "Copying the current public URL…",
    copy_action_schema: "Copying the current Action schema…",
    copy_world_engine_key: "Copying the World Engine access key…",
    diagnose: "Running bounded connection diagnostics…"
  };
  var CONNECTION_SUCCESS = {
    copy_gpt_instructions: "GPT instructions copied. Paste them into the GPT Instructions field.",
    copy_public_url: "Public URL copied.",
    copy_action_schema: "Current Action schema copied. Replace the old schema in GPT Builder, confirm its mode list includes resume, and click Update.",
    copy_world_engine_key: "World Engine access key copied. Paste it into the Bearer field.",
    diagnose: "The World Engine link is ready. Companion cannot inspect your private GPT Builder settings."
  };
  var CONNECTION_FAILURE = {
    copy_gpt_instructions: "The GPT instructions could not be copied.",
    copy_public_url: "The public URL is not ready to copy.",
    copy_action_schema: "The Action schema is not ready to copy.",
    copy_world_engine_key: "The World Engine access key could not be copied. No key was displayed.",
    diagnose: "Diagnostics found a connection problem. Local play is unaffected."
  };

  async function runConnectionSetup(action, button) {
    if (!Object.prototype.hasOwnProperty.call(CONNECTION_PROGRESS, action)) { return; }
    var output = byId("connection-output");
    button.disabled = true;
    output.textContent = CONNECTION_PROGRESS[action];
    try {
      var result = await window.pywebview.api.connection_setup(action);
      output.textContent = result && result.ok ? CONNECTION_SUCCESS[action] : CONNECTION_FAILURE[action];
      if (action === "diagnose") { await refresh(); }
    } catch (_error) {
      output.textContent = CONNECTION_FAILURE[action];
    } finally {
      button.disabled = false;
      button.focus();
    }
  }

  async function retryEndpoint() {
    var button = byId("prepare-gpt-link");
    var output = byId("connection-output");
    button.disabled = true;
    output.textContent = "Preparing the secure World Engine link…";
    try {
      var result = await window.pywebview.api.retry_endpoint();
      output.textContent = result && result.ok
        ? "The World Engine link is ready. Continue with GPT Builder."
        : "World Engine couldn’t prepare the secure link. Try again. Local play is unaffected.";
      await refresh();
    } catch (_error) {
      output.textContent = "World Engine couldn’t prepare the secure link. Try again. Local play is unaffected.";
    } finally {
      renderConnection(latest || {});
    }
  }

  async function acknowledgeReimport() {
    var output = byId("connection-output");
    output.textContent = "Recording the schema re-import acknowledgment…";
    try {
      var result = await window.pywebview.api.acknowledge_action_reimport();
      output.textContent = result && result.ok
        ? "Schema re-import acknowledged."
        : "The acknowledgment was not recorded.";
      await refresh();
      return Boolean(result && result.ok);
    } catch (_error) {
      output.textContent = "The acknowledgment was not recorded.";
      return false;
    }
  }

  async function configureNgrok() {
    var field = byId("ngrok-token");
    var output = byId("connection-output");
    var button = byId("configure-ngrok");
    var token = field.value;
    field.value = "";
    button.disabled = true;
    output.textContent = "Validating the optional ngrok provider locally…";
    try {
      var result = await window.pywebview.api.configure_ngrok(token);
      output.textContent = result && result.ok
        ? "The optional ngrok provider is ready."
        : "ngrok setup did not complete. Local play is unaffected.";
      await refresh();
    } catch (_error) {
      output.textContent = "ngrok setup did not complete. Local play is unaffected.";
    } finally {
      token = "";
      button.disabled = false;
    }
  }

  async function openGptExternal(target, button) {
    var output = byId("connection-output");
    if (button) { button.disabled = true; }
    try {
      var result = await window.pywebview.api.open_external(target);
      if (!result || !result.ok) {
        output.textContent = target === "gpt_builder" ? "GPT Builder could not be opened." : "Setup is saved, but ChatGPT could not be opened.";
        return false;
      }
      if (target === "gpt_builder") { output.textContent = "GPT Builder opened. Keep this setup window beside it."; }
      return true;
    } catch (_error) {
      output.textContent = target === "gpt_builder" ? "GPT Builder could not be opened." : "Setup is saved, but ChatGPT could not be opened.";
      return false;
    } finally {
      if (button) { button.disabled = false; }
    }
  }

  async function playInChatGPT(button) {
    if (!safeObject(safeObject(latest).save_slot).slot_id && !safeObject(latest).campaign) {
      openOverlay("new-game-dialog", button);
      return;
    }
    var connection = safeObject(safeObject(latest).connection);
    var complete = gptSetupComplete(latest) && connection.action_reimport_required !== true;
    if (!complete) {
      openOverlay("gpt-setup-dialog", button);
      return;
    }
    button.disabled = true;
    var opened = await openGptExternal("gpt_play", null);
    button.disabled = false;
    if (!opened) { openOverlay("gpt-setup-dialog", button); }
  }

  async function saveAndPlay() {
    syncGptSetup();
    var button = byId("save-play-chatgpt");
    if (button.disabled) {
      byId("connection-output").textContent = "Paste a valid ChatGPT GPT link and confirm the Builder steps before continuing.";
      if (!validGptEntry(byId("gpt-entry-url").value) && !gptSetupComplete(latest)) { byId("gpt-entry-url").focus(); }
      return;
    }
    var output = byId("connection-output");
    var value = String(byId("gpt-entry-url").value || "").trim();
    button.disabled = true;
    byId("gpt-setup-dialog").setAttribute("aria-busy", "true");
    output.textContent = "Saving your ChatGPT play entry…";
    try {
      if (value) {
        var saved = await window.pywebview.api.save_gpt_entry_url(value);
        if (!saved || !saved.ok) {
          output.textContent = "That GPT link was not accepted. Copy the saved GPT link from ChatGPT and try again.";
          byId("gpt-entry-url").setAttribute("aria-invalid", "true");
          byId("gpt-entry-url").focus();
          return;
        }
        gptEntrySaved = true;
      }
      var acknowledged = await acknowledgeReimport();
      if (!acknowledged) { return; }
      gptEntrySaved = true;
      byId("gpt-entry-url").value = "";
      byId("gpt-setup-confirm").checked = false;
      closeOverlay("gpt-setup-dialog", false);
      var opened = await openGptExternal("gpt_play", null);
      if (!opened) { openOverlay("gpt-setup-dialog", byId("play-chatgpt-button")); }
      await refresh();
    } catch (_error) {
      output.textContent = "Setup could not be saved. Nothing was sent to ChatGPT.";
    } finally {
      byId("gpt-setup-dialog").removeAttribute("aria-busy");
      syncGptSetup();
    }
  }

  function integerValue(id, fallback) {
    var value = Number.parseInt(byId(id).value, 10);
    return Number.isFinite(value) ? value : fallback;
  }

  function authoringSpec() {
    return {
      seed: String(byId("world-seed").value || "my-world"),
      namespace: String(byId("world-namespace").value || "bootstrap"),
      mode: String(byId("world-mode").value || "bootstrap"),
      config: {
        location_count: integerValue("count-locations", 6),
        faction_count: integerValue("count-factions", 3),
        npcs_per_faction: integerValue("count-npcs", 2),
        resource_count: integerValue("count-resources", 6),
        quest_count: integerValue("count-quests", 2)
      },
      days: integerValue("dry-days", 30)
    };
  }

  function syncForge() {
    var allowed = {
      initial: ["stage"],
      staged: ["validate"],
      validated: ["dry_run"],
      dry_run_passed: ["promote"],
      promoted: []
    }[forgeState] || ["stage"];
    var confirmed = byId("promote-confirm").checked;
    document.querySelectorAll("[data-author]").forEach(function (button) {
      var action = button.dataset.author;
      button.disabled = allowed.indexOf(action) === -1 || (action === "promote" && !confirmed);
      button.dataset.complete = ({ staged: 1, validated: 2, dry_run_passed: 3, promoted: 4 }[forgeState] || 0) >=
        ({ stage: 1, validate: 2, dry_run: 3, promote: 4 }[action] || 0) ? "true" : "false";
    });
    byId("promote-confirm").disabled = forgeState !== "dry_run_passed";
  }

  function resetForge() {
    forgeState = "initial";
    byId("promote-confirm").checked = false;
    byId("authoring-output").textContent = "Settings changed. Stage a new isolated batch to continue.";
    syncForge();
  }

  function authoringMessage(action, result) {
    if (!result || !result.ok) {
      return "The " + action.replace("_", " ") + " gate did not pass. Authoritative world state was not changed.";
    }
    if (action === "stage") {
      var counts = safeObject(safeObject(result.manifest).counts);
      var details = Object.keys(counts).slice(0, 8).map(function (key) { return key.replace(/_/g, " ") + ": " + numberText(counts[key]); });
      return "Batch staged in isolation." + (details.length ? " " + details.join(" · ") : "");
    }
    if (action === "validate") { return "Validation passed. The batch is eligible for a dry run."; }
    if (action === "dry_run") { return "Dry run passed for " + numberText(result.days) + " days. Promotion remains locked until confirmed."; }
    return "Promotion completed atomically. The Session will refresh from authoritative state.";
  }

  async function runAuthoring(action, button) {
    if (!apiReady()) { return; }
    if (action === "promote" && (forgeState !== "dry_run_passed" || !byId("promote-confirm").checked)) {
      byId("authoring-output").textContent = "Confirm promotion after a successful dry run.";
      return;
    }
    var output = byId("authoring-output");
    var forge = byId("forge-dialog");
    forge.setAttribute("aria-busy", "true");
    document.querySelectorAll("[data-author]").forEach(function (gate) { gate.disabled = true; });
    output.textContent = "Running the " + action.replace("_", " ") + " gate…";
    try {
      var result = await window.pywebview.api.authoring(action, String(byId("world-batch").value || ""), authoringSpec());
      var passed = action === "stage" ? result && result.ok && result.status === "staged" :
        action === "validate" ? result && result.ok && result.valid === true :
          action === "dry_run" ? result && result.ok && result.passed === true :
            result && result.ok && result.status === "promoted";
      if (passed) { forgeState = { stage: "staged", validate: "validated", dry_run: "dry_run_passed", promote: "promoted" }[action]; }
      output.textContent = authoringMessage(action, passed ? result : null);
      if (forgeState === "promoted") {
        await refresh();
        closeOverlay("forge-dialog", false);
        openOverlay("map-dialog", byId("map-button"));
      }
    } catch (_error) {
      output.textContent = "The authoring gate could not complete. Authoritative world state was not changed.";
    } finally {
      forge.removeAttribute("aria-busy");
      syncForge();
      if (button && !button.disabled) { button.focus(); }
    }
  }

  function setContextDrawer(open) {
    var panel = byId("context-panel");
    var restore = byId("drawer-restore");
    panel.classList.toggle("drawer-closed", !open);
    restore.hidden = open;
    byId("drawer-toggle").setAttribute("aria-expanded", open ? "true" : "false");
  }

  function wireChrome() {
    [["map-button", "map-dialog"], ["character-button", "character-dialog"],
      ["journal-button", "journal-dialog"], ["settings-button", "settings-dialog"],
      ["combat-map-button", "map-dialog"]].forEach(function (pair) {
      byId(pair[0]).addEventListener("click", function (event) { openOverlay(pair[1], event.currentTarget); });
    });
    byId("attention-review").addEventListener("click", function (event) { openOverlay("journal-dialog", event.currentTarget); });
    byId("open-reimport-setup").addEventListener("click", function (event) { openOverlay("gpt-setup-dialog", event.currentTarget); });
    byId("refresh-button").addEventListener("click", refresh);
    byId("drawer-toggle").addEventListener("click", function () { setContextDrawer(false); });
    byId("drawer-restore").addEventListener("click", function () { setContextDrawer(true); });
    var compact = window.matchMedia("(max-width: 980px)");
    setContextDrawer(!compact.matches);
    compact.addEventListener("change", function (event) { if (!event.matches) { setContextDrawer(true); } });
    byId("play-chatgpt-button").addEventListener("click", function (event) { playInChatGPT(event.currentTarget); });
    byId("new-game-button").addEventListener("click", function (event) { openOverlay("new-game-dialog", event.currentTarget); });
    byId("campaigns-button").addEventListener("click", function (event) { openOverlay("campaigns-dialog", event.currentTarget); });
    byId("settings-gpt-setup").addEventListener("click", function (event) {
      var opener = event.currentTarget;
      closeOverlay("settings-dialog", false);
      window.setTimeout(function () { openOverlay("gpt-setup-dialog", opener); }, 0);
    });
  }

  function wireSettingsAndForge() {
    document.querySelectorAll("[data-connection-action]").forEach(function (button) {
      button.addEventListener("click", function () { runConnectionSetup(button.dataset.connectionAction, button); });
    });
    byId("prepare-gpt-link").addEventListener("click", retryEndpoint);
    byId("open-gpt-builder").addEventListener("click", function (event) { openGptExternal("gpt_builder", event.currentTarget); });
    byId("save-play-chatgpt").addEventListener("click", saveAndPlay);
    byId("gpt-entry-url").addEventListener("input", syncGptSetup);
    byId("gpt-setup-confirm").addEventListener("change", syncGptSetup);
    byId("create-game-button").addEventListener("click", createNewGame);
    byId("new-game-name").addEventListener("keydown", function (event) {
      if (event.key === "Enter") { event.preventDefault(); createNewGame(); }
    });
    byId("new-game-name").addEventListener("input", function () {
      if (!byId("create-game-button").disabled) { pendingNewGameRequestId = null; }
    });
    byId("show-archived").addEventListener("change", renderCampaignList);
    byId("pbem-policy-toggle").addEventListener("change", function (event) {
      setPbemPolicy(event.currentTarget.checked);
    });
    byId("forge-fields").addEventListener("input", resetForge);
    byId("forge-fields").addEventListener("change", resetForge);
    byId("promote-confirm").addEventListener("change", syncForge);
    document.querySelectorAll("[data-author]").forEach(function (button) {
      button.addEventListener("click", function () { runAuthoring(button.dataset.author, button); });
    });
    syncForge();
  }

  async function initialize() {
    if (initialized) { return; }
    initialized = true;
    wireDialogs();
    wireChrome();
    wireSettingsAndForge();
    if (window.WorldEngineAmbience) { window.WorldEngineAmbience.bind(); }
    if (apiReady()) {
      try {
        var boot = await window.pywebview.api.bootstrap();
        bootstrapState = safeObject(boot);
        renderPbemPolicy(bootstrapState.pbem_policy);
        gptEntrySaved = gptSetupComplete({});
        var defaults = safeObject(boot.generation_defaults);
        var config = safeObject(defaults.config);
        if (defaults.seed) { byId("world-seed").value = String(defaults.seed); }
        if (defaults.namespace) { byId("world-namespace").value = String(defaults.namespace); }
        if (defaults.mode) { byId("world-mode").value = String(defaults.mode); }
        [["count-locations", "location_count"], ["count-factions", "faction_count"],
          ["count-npcs", "npcs_per_faction"], ["count-resources", "resource_count"],
          ["count-quests", "quest_count"]].forEach(function (pair) {
          if (config[pair[1]] !== undefined) { byId(pair[0]).value = String(config[pair[1]]); }
        });
      } catch (_error) { showNotice("The local engine has not finished starting."); }
      await refresh();
      window.setInterval(refresh, 4000);
    } else {
      showNotice("Waiting for the bundled desktop bridge.");
    }
  }

  window.addEventListener("pywebviewready", initialize, { once: true });
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { if (apiReady()) { initialize(); } }, { once: true });
  } else if (apiReady()) { initialize(); }
}());
