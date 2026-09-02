(function () {
  "use strict";

  var context = null, master = null, timer = null;
  var voices = [], active = false, wanted = false, transition = null;
  var profile = "calm", requestedProfile = "auto", inferredProfile = "calm";
  var patternStep = 0, scheduledEvents = 0;
  var PROFILES = {
    calm: { bpm: 68, root: 48, scale: [0, 2, 4, 7, 9], chords: [[0, 4, 7], [5, 9, 12], [2, 5, 9], [0, 4, 9]], melody: [4, 2, 1, 2, 4, 3, 1, 0] },
    travel: { bpm: 92, root: 50, scale: [0, 2, 4, 7, 9], chords: [[0, 4, 7], [2, 5, 9], [5, 9, 12], [4, 7, 11]], melody: [0, 1, 2, 4, 3, 2, 1, 3] },
    tension: { bpm: 76, root: 46, scale: [0, 1, 3, 6, 8], chords: [[0, 3, 6], [1, 6, 8], [0, 3, 8], [3, 6, 11]], melody: [0, 2, 1, 4, 2, 3, 1, 0] },
    combat: { bpm: 124, root: 43, scale: [0, 2, 3, 7, 8], chords: [[0, 3, 7], [2, 7, 10], [3, 7, 12], [0, 8, 10]], melody: [0, 2, 4, 3, 2, 1, 4, 2] },
    fantasy: { bpm: 82, root: 52, scale: [0, 2, 3, 7, 9], chords: [[0, 3, 7], [5, 9, 12], [3, 7, 10], [2, 7, 9]], melody: [0, 3, 2, 4, 1, 3, 4, 2] }
  };

  function byId(id) { return document.getElementById(id); }
  function controls() {
    return { toggle: byId("ambience-toggle"), volume: byId("ambience-volume"), profile: byId("ambience-profile"), status: byId("ambience-status") };
  }
  function status(message, state) {
    var output = controls().status;
    if (output) { output.textContent = message; output.dataset.state = state; }
  }
  function syncControls() {
    var c = controls();
    if (c.toggle) {
      c.toggle.textContent = wanted ? "Pause music" : "Play music";
      c.toggle.setAttribute("aria-pressed", wanted ? "true" : "false");
    }
    if (c.profile && c.profile.value !== requestedProfile) { c.profile.value = requestedProfile; }
  }
  function midi(note) { return 440 * Math.pow(2, (note - 69) / 12); }
  function setParam(param, value, at) {
    if (!param) { return; }
    if (typeof param.setValueAtTime === "function") { param.setValueAtTime(value, at); }
    else { param.value = value; }
  }
  function ramp(param, value, at) {
    if (param && typeof param.linearRampToValueAtTime === "function") { param.linearRampToValueAtTime(value, at); }
    else if (param) { param.value = value; }
  }
  function setVolume(value) {
    if (!master || !context) { return; }
    var normalized = Math.max(0, Math.min(100, Number(value) || 0)) / 100;
    var level = normalized * normalized * 0.18;
    if (typeof master.gain.setTargetAtTime === "function") { master.gain.setTargetAtTime(level, context.currentTime, 0.03); }
    else { master.gain.value = level; }
  }
  function removeVoice(record) {
    var index = voices.indexOf(record);
    if (index >= 0) { voices.splice(index, 1); }
  }
  function voice(role, frequency, at, duration, level, type) {
    var oscillator = context.createOscillator();
    var envelope = context.createGain();
    var record = { source: oscillator, role: role };
    oscillator.type = type || "triangle";
    setParam(oscillator.frequency, frequency, at);
    setParam(envelope.gain, 0.0001, at);
    ramp(envelope.gain, level, at + Math.min(0.08, duration * 0.2));
    ramp(envelope.gain, 0.0001, at + duration);
    oscillator.connect(envelope);
    envelope.connect(master);
    oscillator.onended = function () { removeVoice(record); };
    oscillator.start(at);
    oscillator.stop(at + duration + 0.02);
    voices.push(record);
    scheduledEvents += 1;
  }
  function scheduleStep() {
    if (!context || !active) { return; }
    var score = PROFILES[profile] || PROFILES.calm;
    var stepSeconds = 60 / score.bpm / 4;
    var at = context.currentTime + 0.025;
    var chordIndex = Math.floor(patternStep / 16) % score.chords.length;
    if (patternStep % 16 === 0) {
      score.chords[chordIndex].forEach(function (interval, index) {
        voice("pad", midi(score.root + interval), at, stepSeconds * 14, index ? 0.035 : 0.045, index ? "triangle" : "sine");
      });
    }
    if (patternStep % 4 === 0) {
      var bassInterval = score.chords[chordIndex][0];
      voice("bass", midi(score.root - 12 + bassInterval), at, stepSeconds * 2.5, profile === "combat" ? 0.11 : 0.075, "sine");
    }
    if (patternStep % 2 === 0) {
      var melodyIndex = score.melody[(patternStep / 2) % score.melody.length];
      voice("melody", midi(score.root + 12 + score.scale[melodyIndex]), at, stepSeconds * 1.45, 0.045, profile === "fantasy" ? "sine" : "triangle");
    }
    if (patternStep % (profile === "combat" ? 1 : 2) === 0) {
      voice("rhythm", profile === "combat" && patternStep % 4 === 0 ? 92 : 164, at, stepSeconds * 0.3, profile === "combat" ? 0.035 : 0.018, "square");
    }
    patternStep = (patternStep + 1) % 64;
  }
  function clearMusic() {
    if (timer !== null) { window.clearInterval(timer); timer = null; }
    voices.slice().forEach(function (record) { try { record.source.stop(); } catch (_ignored) {} });
    voices = [];
  }
  function beginSequence() {
    clearMusic();
    patternStep = 0;
    scheduleStep();
    var score = PROFILES[profile] || PROFILES.calm;
    timer = window.setInterval(scheduleStep, 60 / score.bpm / 4 * 1000);
  }
  function createContext() {
    var Audio = window.AudioContext || window.webkitAudioContext;
    if (!Audio) { throw new Error("Web Audio unavailable"); }
    context = new Audio();
    master = context.createGain();
    master.gain.value = 0;
    master.connect(context.destination);
    setVolume(controls().volume ? controls().volume.value : 35);
  }
  function startNow() {
    try {
      if (!context) { createContext(); }
      return Promise.resolve(context.resume ? context.resume() : undefined).then(function () {
        if (context.state && context.state !== "running") { throw new Error("Audio did not start"); }
        active = true;
        beginSequence();
        status("Local " + profile + " music playing", "playing");
        return true;
      }).catch(function () { return false; });
    } catch (_error) { return Promise.resolve(false); }
  }
  function pauseNow() {
    clearMusic();
    return Promise.resolve(context && context.suspend ? context.suspend() : undefined).then(function () {
      active = false;
      status("Local music paused", "paused");
    });
  }
  function request(next) {
    wanted = Boolean(next);
    syncControls();
    if (transition) { return transition; }
    transition = (function loop() {
      if (wanted === active) { return Promise.resolve(); }
      return (wanted ? startNow() : pauseNow()).then(function (ok) {
        if (ok === false) {
          wanted = false;
          active = false;
          status("Audio unavailable. Your game is unaffected.", "error");
          syncControls();
        }
        return loop();
      });
    }()).finally(function () { transition = null; });
    return transition;
  }
  function weatherText(value) {
    if (Array.isArray(value)) { return value.map(weatherText).join(" "); }
    if (value && typeof value === "object") { return String(value.condition || value.name || value.summary || ""); }
    return String(value || "");
  }
  function infer(data) {
    var value = data || {};
    var scene = String(value.scene_type || "").toLowerCase();
    var weather = weatherText(value.weather).toLowerCase();
    if (value.combat) { return "combat"; }
    if (/travel|journey|road|voyage/.test(scene)) { return "travel"; }
    if (/ritual|magic|arcane|dream/.test(scene)) { return "fantasy"; }
    if (/storm|danger|tension|thunder|combat/.test(scene + " " + weather)) { return "tension"; }
    return "calm";
  }
  function applyProfile(next) {
    if (!PROFILES[next] || profile === next) { return; }
    profile = next;
    if (active) {
      beginSequence();
      status("Local " + profile + " music playing", "playing");
    } else { status("Local " + profile + " music off", "off"); }
  }
  function setContext(data) {
    inferredProfile = infer(data);
    if (requestedProfile === "auto") { applyProfile(inferredProfile); }
  }
  function setProfile(next) {
    if (next !== "auto" && !PROFILES[next]) { return; }
    requestedProfile = next;
    syncControls();
    applyProfile(next === "auto" ? inferredProfile : next);
  }
  function bind() {
    var c = controls();
    if (!c.toggle || !c.volume || !c.status || c.toggle.dataset.bound === "true") { return; }
    c.toggle.dataset.bound = "true";
    syncControls();
    status("Local " + profile + " music off", "off");
    c.toggle.addEventListener("click", function () { return request(!wanted); });
    c.volume.addEventListener("input", function () { setVolume(c.volume.value); });
    if (c.profile) { c.profile.addEventListener("change", function () { setProfile(c.profile.value); }); }
    window.addEventListener("pagehide", function () {
      wanted = false;
      clearMusic();
      if (context && context.close) { context.close(); }
    });
  }
  window.WorldEngineAmbience = {
    bind: bind,
    setContext: setContext,
    setProfile: setProfile,
    diagnostics: function () {
      return {
        active: active,
        wanted: wanted,
        profile: profile,
        requested_profile: requestedProfile,
        context_state: context ? String(context.state || "") : null,
        voice_count: voices.length,
        voice_roles: voices.map(function (record) { return record.role; }),
        pattern_step: patternStep,
        scheduled_events: scheduledEvents
      };
    }
  };
  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", bind, { once: true }); }
  else { bind(); }
}());
