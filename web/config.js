/*
 * ИШЕНИМ — настройки подключения к API
 */
(function (global) {
  'use strict';

  function normalizeBase(value) {
    if (typeof value !== 'string') return '';
    var base = value.trim();
    if (!base) return '';
    return base.replace(/\/+$/, '');
  }

  var configured = normalizeBase(global.ISHENIM_API_BASE)
    || normalizeBase(global.ELDIK_API_BASE);

  var sameOrigin = '';

  if (global.location && /^https?:$/.test(global.location.protocol)) {
    sameOrigin = normalizeBase(global.location.origin);
  }

  var apiBase = configured || sameOrigin;

  global.ISHENIM_API_BASE = apiBase;
  global.ELDIK_API_BASE = apiBase;

})(window);