/**
 * Configuración automática del endpoint de la API para el Panel CMS.
 * - Local (localhost / 127.0.0.1): http://127.0.0.1:8001
 * - Producción: https://cms-core-api.onrender.com
 */
(function () {
  'use strict';

  if (window.CMS_API_URL) {
    return;
  }

  const hostname = (window.location && window.location.hostname) || '';
  const isLocal =
    hostname === 'localhost' ||
    hostname === '127.0.0.1' ||
    hostname === '' ||
    (window.location && window.location.protocol === 'file:');

  window.CMS_API_URL = isLocal
    ? 'http://127.0.0.1:8001'
    : 'https://cms-core-api.onrender.com';
})();
