(function () {
  const host = location.hostname.replace(/^www\./, '');
  const sites = {
    'graphicsrepair.ca': ['G-H2Y2JZQ4KJ', 'https://e.graphicsrepair.ca'],
    'graphicsrepair.com': ['G-SV2F5DHC72', 'https://e.graphicsrepair.com'],
    'gpufix.ca': ['G-R35MHPFKSB', 'https://e.gpufix.ca'],
    'fixgpu.ca': ['G-R94GBM9CVL', 'https://e.fixgpu.ca'],
  };
  if (!Object.hasOwn(sites, host) || window.mrcAnalyticsLoaded) return;
  window.mrcAnalyticsLoaded = true;
  !function(w,d,s,u){if(w.oaiq)return;var q=function(){q.q.push(arguments)};q.q=[];w.oaiq=q;var j=d.createElement(s);j.async=1;j.src=u;var f=d.getElementsByTagName(s)[0];f.parentNode.insertBefore(j,f);}(window,document,"script","https://bzrcdn.openai.com/sdk/oaiq.min.js");oaiq("init",{pixelId:"PMi9aHHzAMjaEnLt4m4wgH"});
  const [measurementId, apiHost] = sites[host];

  function load(src) {
    const script = document.createElement('script');
    script.async = true;
    script.src = src;
    document.head.appendChild(script);
  }

  window.dataLayer = window.dataLayer || [];
  window.gtag = window.gtag || function () { window.dataLayer.push(arguments); };
  window.gtag('js', new Date());
  window.gtag('config', measurementId);
  load('https://www.googletagmanager.com/gtag/js?id=' + measurementId);

  // Queue the default instance until the self-hosted PostHog SDK loads.
  if (!window.posthog) {
    const posthog = window.posthog = [];
    posthog.__SV = 1;
    posthog._i = [];
    posthog.init = (token, options) => posthog._i.push([token, options, 'posthog']);
    posthog.init('phc_CQKVE4xzQdjKyrmmh2bmvwDneoiqgCS47bFzyiiNLiEX', {
      api_host: apiHost,
      ui_host: 'https://posthog.a250.ca',
      person_profiles: 'always',
      autocapture: true,
      capture_pageview: true,
      capture_pageleave: true,
    });
    load(apiHost + '/static/array.js');
  }

  if (!window.rdt) {
    const rdt = window.rdt = function () {
      if (rdt.sendEvent) rdt.sendEvent.apply(rdt, arguments);
      else rdt.callQueue.push(arguments);
    };
    rdt.callQueue = [];
    load('https://www.redditstatic.com/ads/pixel.js');
    rdt('init', 'a2_k55egzmwtxgz');
    rdt('track', 'PageVisit');
  }

  if (!window.fbq) {
    const fbq = window.fbq = function () {
      if (fbq.callMethod) fbq.callMethod.apply(fbq, arguments);
      else fbq.queue.push(arguments);
    };
    window._fbq = window._fbq || fbq;
    fbq.push = fbq;
    fbq.loaded = true;
    fbq.version = '2.0';
    fbq.queue = [];
    load('https://connect.facebook.net/en_US/fbevents.js');
    fbq('init', '1764271592154730');
    fbq('track', 'PageView');
  }
})();
