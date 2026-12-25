/* rom.bar v2.1 — Collectible Cartridge SVG renderer (100% faithful to voss Concept v2.1) */
(function (global) {
  "use strict";

  const PRESETS = {
  "gtd": {
    "label": "GTD",
    "shell": [
      "#E0CE9F",
      "#D4BE8A",
      "#BEA772"
    ],
    "ridgeFill": "rgba(36,31,27,0.30)",
    "ridgeHi": "rgba(255,250,235,0.55)",
    "titleBg": "#241F1B",
    "titleFg": "#FAF3E0",
    "art": "<!-- GTD: Cream field-checklist pad + ochre header + bold vermilion check stamp -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#FAF4E4\"/>\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"15\" fill=\"#E39D2B\"/>\n      <line x1=\"12\" y1=\"43\" x2=\"96\" y2=\"43\" stroke=\"#241F1B\" stroke-width=\"1.6\"/>\n      <!-- Header micro-bars -->\n      <rect x=\"18\" y=\"33.5\" width=\"22\" height=\"4\" rx=\"1\" fill=\"#241F1B\"/>\n      <circle cx=\"87\" cy=\"35.5\" r=\"2.5\" fill=\"#FAF4E4\" stroke=\"#241F1B\" stroke-width=\"1.2\"/>\n      <!-- Checklist rows -->\n      <rect x=\"19\" y=\"50\" width=\"8\" height=\"8\" rx=\"1.2\" fill=\"#E39D2B\" stroke=\"#241F1B\" stroke-width=\"1.4\"/>\n      <path d=\"M21 54 L22.8 55.8 L25.6 52.2\" fill=\"none\" stroke=\"#241F1B\" stroke-width=\"1.5\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/>\n      <line x1=\"32\" y1=\"54\" x2=\"64\" y2=\"54\" stroke=\"#241F1B\" stroke-width=\"2.2\" stroke-linecap=\"round\"/>\n\n      <rect x=\"19\" y=\"63\" width=\"8\" height=\"8\" rx=\"1.2\" fill=\"#FAF4E4\" stroke=\"#241F1B\" stroke-width=\"1.4\"/>\n      <line x1=\"32\" y1=\"67\" x2=\"58\" y2=\"67\" stroke=\"#5A5147\" stroke-width=\"2.2\" stroke-linecap=\"round\"/>\n\n      <rect x=\"19\" y=\"76\" width=\"8\" height=\"8\" rx=\"1.2\" fill=\"#FAF4E4\" stroke=\"#241F1B\" stroke-width=\"1.4\"/>\n      <line x1=\"32\" y1=\"80\" x2=\"52\" y2=\"80\" stroke=\"#5A5147\" stroke-width=\"2.2\" stroke-linecap=\"round\"/>\n\n      <!-- Vermilion check-stamp emblem -->\n      <circle cx=\"76\" cy=\"72\" r=\"14.5\" fill=\"#D94B30\" stroke=\"#241F1B\" stroke-width=\"1.8\"/>\n      <circle cx=\"76\" cy=\"72\" r=\"11.2\" fill=\"none\" stroke=\"#FAF4E4\" stroke-width=\"1\" stroke-dasharray=\"2.5 2\"/>\n      <path d=\"M70 72.3 L74.2 76.5 L82.5 67.5\" fill=\"none\" stroke=\"#FAF4E4\" stroke-width=\"3\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/>"
  },
  "datbox": {
    "label": "DATBOX",
    "shell": [
      "#7B8C9E",
      "#67788A",
      "#536374"
    ],
    "ridgeFill": "rgba(20,25,32,0.38)",
    "ridgeHi": "rgba(235,245,255,0.38)",
    "titleBg": "#1F2933",
    "titleFg": "#F4F6F8",
    "art": "<!-- DATBOX: Archival steel card drawer with staggered colored index tabs + brass pull -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#EAE4D5\"/>\n      <!-- Subtle archival grid lines -->\n      <line x1=\"12\" y1=\"40\" x2=\"96\" y2=\"40\" stroke=\"rgba(36,31,27,0.08)\" stroke-width=\"1\"/>\n      <line x1=\"12\" y1=\"52\" x2=\"96\" y2=\"52\" stroke=\"rgba(36,31,27,0.08)\" stroke-width=\"1\"/>\n      <!-- Staggered protruding index tabs behind drawer -->\n      <path d=\"M20 53 L20 37 Q20 34 23 34 L41 34 Q44 34 44 37 L44 53 Z\" fill=\"#F2D991\" stroke=\"#241F1B\" stroke-width=\"1.6\"/>\n      <line x1=\"25\" y1=\"40\" x2=\"38\" y2=\"40\" stroke=\"#241F1B\" stroke-width=\"1.5\" stroke-linecap=\"round\"/>\n\n      <path d=\"M40 53 L40 33 Q40 30 43 30 L64 30 Q67 30 67 33 L67 53 Z\" fill=\"#467BD1\" stroke=\"#241F1B\" stroke-width=\"1.6\"/>\n      <line x1=\"46\" y1=\"36.5\" x2=\"60\" y2=\"36.5\" stroke=\"#FAF6EE\" stroke-width=\"1.5\" stroke-linecap=\"round\"/>\n\n      <path d=\"M62 53 L62 39 Q62 36 65 36 L85 36 Q88 36 88 39 L88 53 Z\" fill=\"#DC5940\" stroke=\"#241F1B\" stroke-width=\"1.6\"/>\n      <line x1=\"68\" y1=\"42\" x2=\"81\" y2=\"42\" stroke=\"#FAF6EE\" stroke-width=\"1.5\" stroke-linecap=\"round\"/>\n\n      <!-- Archival steel drawer front -->\n      <rect x=\"17\" y=\"48\" width=\"74\" height=\"39\" rx=\"2.5\" fill=\"#46586B\" stroke=\"#241F1B\" stroke-width=\"1.8\"/>\n      <line x1=\"18.5\" y1=\"50\" x2=\"89.5\" y2=\"50\" stroke=\"rgba(255,255,255,0.25)\" stroke-width=\"1.2\"/>\n      <!-- Binder stripe on left -->\n      <rect x=\"17\" y=\"48\" width=\"9\" height=\"39\" rx=\"1.5\" fill=\"#324150\" stroke=\"#241F1B\" stroke-width=\"1.4\"/>\n      <!-- Brass label frame -->\n      <rect x=\"38\" y=\"54\" width=\"38\" height=\"13\" rx=\"1.5\" fill=\"#F5EFE0\" stroke=\"#241F1B\" stroke-width=\"1.5\"/>\n      <line x1=\"44\" y1=\"60.5\" x2=\"70\" y2=\"60.5\" stroke=\"#241F1B\" stroke-width=\"1.8\" stroke-linecap=\"round\"/>\n      <!-- Brass drawer pull handle -->\n      <path d=\"M45 73 L69 73 Q72 73 72 76 L72 79 Q72 82 69 82 L45 82 Q42 82 42 79 L42 76 Q42 73 45 73 Z\" fill=\"#E3B346\" stroke=\"#241F1B\" stroke-width=\"1.6\"/>\n      <rect x=\"47\" y=\"76\" width=\"20\" height=\"3\" rx=\"1\" fill=\"#241F1B\"/>"
  },
  "clrcat": {
    "label": "CLR CAT",
    "shell": [
      "#EFEAE0",
      "#E5DFD2",
      "#CFC7B6"
    ],
    "ridgeFill": "rgba(36,31,27,0.26)",
    "ridgeHi": "rgba(255,255,255,0.75)",
    "titleBg": "#241F1B",
    "titleFg": "#FAF6EE",
    "art": "<!-- CLR CAT: Crisp 5-color swatch band + iconic geometric cat head emblem -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#FAF7F0\"/>\n      <!-- 5-bar swatch spectrum band -->\n      <rect x=\"12\" y=\"28\" width=\"17\" height=\"19\" fill=\"#DE5442\"/>\n      <rect x=\"29\" y=\"28\" width=\"17\" height=\"19\" fill=\"#E9A732\"/>\n      <rect x=\"46\" y=\"28\" width=\"16\" height=\"19\" fill=\"#3BA674\"/>\n      <rect x=\"62\" y=\"28\" width=\"17\" height=\"19\" fill=\"#3D73C7\"/>\n      <rect x=\"79\" y=\"28\" width=\"17\" height=\"19\" fill=\"#7D5AA6\"/>\n      <line x1=\"12\" y1=\"47\" x2=\"96\" y2=\"47\" stroke=\"#241F1B\" stroke-width=\"1.6\"/>\n      <!-- Iconic crisp geometric cat head emblem -->\n      <path d=\"M35 61 L38 50 L47 57 L61 57 L70 50 L73 61 L73 79 Q73 84 67 84 L41 84 Q35 84 35 79 Z\" fill=\"#241F1B\"/>\n      <!-- Inner ears -->\n      <polygon points=\"39.5,58 40.5,53.5 44.5,57\" fill=\"#DE5442\"/>\n      <polygon points=\"68.5,58 67.5,53.5 63.5,57\" fill=\"#DE5442\"/>\n      <!-- Crisp eyes -->\n      <rect x=\"43\" y=\"65\" width=\"6.5\" height=\"6.5\" rx=\"1.2\" fill=\"#FAF7F0\"/>\n      <rect x=\"58.5\" y=\"65\" width=\"6.5\" height=\"6.5\" rx=\"1.2\" fill=\"#FAF7F0\"/>\n      <rect x=\"45.5\" y=\"67.5\" width=\"2.5\" height=\"3.5\" fill=\"#241F1B\"/>\n      <rect x=\"61\" y=\"67.5\" width=\"2.5\" height=\"3.5\" fill=\"#241F1B\"/>\n      <!-- Coral pixel nose -->\n      <polygon points=\"51.5,73.5 56.5,73.5 54,76.8\" fill=\"#E9A732\"/>\n      <!-- Whisker ticks -->\n      <line x1=\"25\" y1=\"69\" x2=\"32.5\" y2=\"70\" stroke=\"#241F1B\" stroke-width=\"1.6\" stroke-linecap=\"round\"/>\n      <line x1=\"25\" y1=\"75\" x2=\"32.5\" y2=\"74.5\" stroke=\"#241F1B\" stroke-width=\"1.6\" stroke-linecap=\"round\"/>\n      <line x1=\"75.5\" y1=\"70\" x2=\"83\" y2=\"69\" stroke=\"#241F1B\" stroke-width=\"1.6\" stroke-linecap=\"round\"/>\n      <line x1=\"75.5\" y1=\"74.5\" x2=\"83\" y2=\"75\" stroke=\"#241F1B\" stroke-width=\"1.6\" stroke-linecap=\"round\"/>"
  },
  "firstcol": {
    "label": "1ST COL",
    "shell": [
      "#C66B4F",
      "#B65B40",
      "#95462F"
    ],
    "ridgeFill": "rgba(36,16,10,0.36)",
    "ridgeHi": "rgba(255,228,214,0.38)",
    "titleBg": "#241F1B",
    "titleFg": "#F9EFE0",
    "art": "<!-- 1ST COL: Mars terracotta crater horizon + starry indigo sky + domed colony base -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#1E2842\"/>\n      <!-- Stars & tiny crescent -->\n      <circle cx=\"24\" cy=\"37\" r=\"1.4\" fill=\"#FAF2DC\"/>\n      <circle cx=\"42\" cy=\"34\" r=\"1\" fill=\"#FAF2DC\"/>\n      <circle cx=\"66\" cy=\"39\" r=\"1.3\" fill=\"#FAF2DC\"/>\n      <circle cx=\"85\" cy=\"35\" r=\"1.1\" fill=\"#FAF2DC\"/>\n      <circle cx=\"31\" cy=\"48\" r=\"1\" fill=\"#FAF2DC\"/>\n      <circle cx=\"77\" cy=\"45\" r=\"5.5\" fill=\"#F2D794\"/>\n      <circle cx=\"79.5\" cy=\"43.5\" r=\"4.8\" fill=\"#1E2842\"/>\n      <!-- Distant Mars ridge -->\n      <path d=\"M12 67 Q36 59 58 65 Q78 60 96 66 L96 91 L12 91 Z\" fill=\"#9E4229\" stroke=\"#241F1B\" stroke-width=\"1.4\"/>\n      <!-- Foreground Mars horizon -->\n      <path d=\"M12 73 Q46 66 96 74 L96 91 L12 91 Z\" fill=\"#D1603D\" stroke=\"#241F1B\" stroke-width=\"1.6\"/>\n      <!-- Crater ellipse -->\n      <ellipse cx=\"32\" cy=\"83\" rx=\"11\" ry=\"3.2\" fill=\"#A64428\" stroke=\"#241F1B\" stroke-width=\"1.2\"/>\n      <ellipse cx=\"77\" cy=\"85\" rx=\"7\" ry=\"2.2\" fill=\"#A64428\" stroke=\"#241F1B\" stroke-width=\"1.1\"/>\n      <!-- Domed colony base + antenna spire -->\n      <line x1=\"62\" y1=\"44\" x2=\"62\" y2=\"57\" stroke=\"#FAF2DC\" stroke-width=\"1.6\" stroke-linecap=\"round\"/>\n      <circle cx=\"62\" cy=\"43.5\" r=\"2\" fill=\"#E8623E\" stroke=\"#FAF2DC\" stroke-width=\"1\"/>\n      <path d=\"M39 71 A16 15 0 0 1 71 71 Z\" fill=\"#FAF2DC\" stroke=\"#241F1B\" stroke-width=\"1.7\"/>\n      <line x1=\"48\" y1=\"59\" x2=\"48\" y2=\"71\" stroke=\"#241F1B\" stroke-width=\"1.2\"/>\n      <line x1=\"62\" y1=\"59\" x2=\"62\" y2=\"71\" stroke=\"#241F1B\" stroke-width=\"1.2\"/>\n      <!-- Side airlock pod -->\n      <rect x=\"69\" y=\"64\" width=\"12\" height=\"7\" rx=\"2\" fill=\"#E8DFC8\" stroke=\"#241F1B\" stroke-width=\"1.5\"/>\n      <rect x=\"52\" y=\"64.5\" width=\"6\" height=\"6.5\" rx=\"1\" fill=\"#241F1B\"/>"
  },
  "repreq": {
    "label": "REPREQ",
    "shell": [
      "#5B6D91",
      "#4A5A7B",
      "#384661"
    ],
    "ridgeFill": "rgba(15,22,36,0.42)",
    "ridgeHi": "rgba(218,232,255,0.34)",
    "titleBg": "#1A2438",
    "titleFg": "#EDF4FF",
    "art": "<!-- REPREQ: Blueprint indigo grid + perforated ticket stub + vermilion stamp -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#263B66\"/>\n      <!-- Crisp blueprint grid -->\n      <g stroke=\"rgba(186,216,255,0.22)\" stroke-width=\"1\">\n        <line x1=\"26\" y1=\"28\" x2=\"26\" y2=\"91\"/><line x1=\"40\" y1=\"28\" x2=\"40\" y2=\"91\"/>\n        <line x1=\"54\" y1=\"28\" x2=\"54\" y2=\"91\"/><line x1=\"68\" y1=\"28\" x2=\"68\" y2=\"91\"/>\n        <line x1=\"82\" y1=\"28\" x2=\"82\" y2=\"91\"/>\n        <line x1=\"12\" y1=\"42\" x2=\"96\" y2=\"42\"/><line x1=\"12\" y1=\"56\" x2=\"96\" y2=\"56\"/>\n        <line x1=\"12\" y1=\"70\" x2=\"96\" y2=\"70\"/><line x1=\"12\" y1=\"84\" x2=\"96\" y2=\"84\"/>\n      </g>\n      <!-- Perforated ticket stub silhouette -->\n      <g transform=\"rotate(-8 54 60)\">\n        <path d=\"M22 43 L86 43 L86 55 A5 5 0 0 0 86 65 L86 77 L22 77 L22 65 A5 5 0 0 0 22 55 Z\"\n              fill=\"#F2F6FC\" stroke=\"#18233A\" stroke-width=\"1.8\"/>\n        <!-- Stub perforation line -->\n        <line x1=\"68\" y1=\"44.5\" x2=\"68\" y2=\"75.5\" stroke=\"#4A6496\" stroke-width=\"1.4\" stroke-dasharray=\"2.5 2.5\"/>\n        <!-- Ticket graphic lines -->\n        <rect x=\"29\" y=\"50\" width=\"31\" height=\"4.5\" rx=\"1\" fill=\"#263B66\"/>\n        <line x1=\"29\" y1=\"60\" x2=\"55\" y2=\"60\" stroke=\"#5D74A1\" stroke-width=\"2\" stroke-linecap=\"round\"/>\n        <line x1=\"29\" y1=\"66.5\" x2=\"48\" y2=\"66.5\" stroke=\"#5D74A1\" stroke-width=\"2\" stroke-linecap=\"round\"/>\n        <!-- Stub barcode -->\n        <line x1=\"74\" y1=\"50\" x2=\"74\" y2=\"70\" stroke=\"#263B66\" stroke-width=\"2\"/>\n        <line x1=\"78.5\" y1=\"50\" x2=\"78.5\" y2=\"70\" stroke=\"#263B66\" stroke-width=\"1.4\"/>\n        <!-- Diagonal stamp bar -->\n        <rect x=\"46\" y=\"54\" width=\"28\" height=\"10\" rx=\"1.5\" fill=\"#DE543E\" stroke=\"#18233A\" stroke-width=\"1.4\" transform=\"rotate(-14 60 59)\"/>\n        <line x1=\"51\" y1=\"59\" x2=\"69\" y2=\"59\" stroke=\"#FAF6EE\" stroke-width=\"1.8\" stroke-linecap=\"round\" transform=\"rotate(-14 60 59)\"/>\n      </g>"
  },
  "find": {
    "label": "FIND",
    "shell": [
      "#778069",
      "#656E58",
      "#4F5744"
    ],
    "ridgeFill": "rgba(20,24,16,0.40)",
    "ridgeHi": "rgba(235,242,222,0.34)",
    "titleBg": "#1A2017",
    "titleFg": "#ECF2E1",
    "art": "<!-- FIND: Olive-charcoal radar / loupe reticle with amber sweep & crosshair -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#20281D\"/>\n      <!-- Radar sweep wedge -->\n      <path d=\"M54 59.5 L54 34 A25.5 25.5 0 0 1 77.5 49.5 Z\" fill=\"rgba(234,168,54,0.32)\"/>\n      <!-- Concentric reticle rings -->\n      <circle cx=\"54\" cy=\"59.5\" r=\"25.5\" fill=\"none\" stroke=\"#68805B\" stroke-width=\"1.5\"/>\n      <circle cx=\"54\" cy=\"59.5\" r=\"16.5\" fill=\"none\" stroke=\"#536848\" stroke-width=\"1.3\"/>\n      <circle cx=\"54\" cy=\"59.5\" r=\"7.5\" fill=\"none\" stroke=\"#68805B\" stroke-width=\"1.3\"/>\n      <!-- Crosshairs -->\n      <line x1=\"22\" y1=\"59.5\" x2=\"86\" y2=\"59.5\" stroke=\"#536848\" stroke-width=\"1.2\"/>\n      <line x1=\"54\" y1=\"31\" x2=\"54\" y2=\"88\" stroke=\"#536848\" stroke-width=\"1.2\"/>\n      <!-- Amber sweep beam -->\n      <line x1=\"54\" y1=\"59.5\" x2=\"76.5\" y2=\"49.5\" stroke=\"#F0B13E\" stroke-width=\"2.2\" stroke-linecap=\"round\"/>\n      <!-- Target blips -->\n      <circle cx=\"66\" cy=\"46\" r=\"3.4\" fill=\"#F0B13E\" stroke=\"#20281D\" stroke-width=\"1.2\"/>\n      <circle cx=\"42\" cy=\"67\" r=\"2.2\" fill=\"#82B86B\"/>\n      <circle cx=\"54\" cy=\"59.5\" r=\"2.4\" fill=\"#FAF4E4\"/>\n      <!-- Corner bracket ticks -->\n      <path d=\"M18 39 L18 34 L23 34 M85 34 L90 34 L90 39 M18 80 L18 85 L23 85 M85 85 L90 85 L90 80\"\n            fill=\"none\" stroke=\"#859E76\" stroke-width=\"1.5\" stroke-linecap=\"square\"/>"
  },
  "kronos": {
    "label": "KRONOS",
    "shell": [
      "#575350",
      "#474340",
      "#353230"
    ],
    "ridgeFill": "rgba(10,8,6,0.48)",
    "ridgeHi": "rgba(255,245,232,0.26)",
    "titleBg": "#171514",
    "titleFg": "#F1D48A",
    "art": "<!-- KRONOS: Dark-face brass chronometer / orbital ring dial -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#1C1A18\"/>\n      <!-- Outer brass bezel ring -->\n      <circle cx=\"54\" cy=\"59.5\" r=\"25.5\" fill=\"#24211E\" stroke=\"#E0B145\" stroke-width=\"2.2\"/>\n      <circle cx=\"54\" cy=\"59.5\" r=\"21.5\" fill=\"none\" stroke=\"rgba(224,177,69,0.35)\" stroke-width=\"1\"/>\n      <!-- Orbital ellipse accent -->\n      <ellipse cx=\"54\" cy=\"59.5\" rx=\"33\" ry=\"10.5\" fill=\"none\" stroke=\"#E0B145\" stroke-width=\"1.3\" stroke-dasharray=\"3 2\" transform=\"rotate(-22 54 59.5)\"/>\n      <!-- Cardinal dial ticks -->\n      <g stroke=\"#F2D791\" stroke-width=\"2\" stroke-linecap=\"round\">\n        <line x1=\"54\" y1=\"37\" x2=\"54\" y2=\"41.5\"/>\n        <line x1=\"54\" y1=\"77.5\" x2=\"54\" y2=\"82\"/>\n        <line x1=\"31.5\" y1=\"59.5\" x2=\"36\" y2=\"59.5\"/>\n        <line x1=\"72\" y1=\"59.5\" x2=\"76.5\" y2=\"59.5\"/>\n      </g>\n      <!-- Minor ticks -->\n      <g stroke=\"rgba(242,215,145,0.55)\" stroke-width=\"1.3\" stroke-linecap=\"round\">\n        <line x1=\"43\" y1=\"40.5\" x2=\"44.5\" y2=\"43\"/>\n        <line x1=\"65\" y1=\"40.5\" x2=\"63.5\" y2=\"43\"/>\n        <line x1=\"43\" y1=\"78.5\" x2=\"44.5\" y2=\"76\"/>\n        <line x1=\"65\" y1=\"78.5\" x2=\"63.5\" y2=\"76\"/>\n      </g>\n      <!-- Brass chronometer hands (10:10) -->\n      <line x1=\"54\" y1=\"59.5\" x2=\"43\" y2=\"50\" stroke=\"#F4D88B\" stroke-width=\"2.6\" stroke-linecap=\"round\"/>\n      <line x1=\"54\" y1=\"59.5\" x2=\"68\" y2=\"49\" stroke=\"#F4D88B\" stroke-width=\"2\" stroke-linecap=\"round\"/>\n      <!-- Coral sweep second hand -->\n      <line x1=\"54\" y1=\"59.5\" x2=\"54\" y2=\"74\" stroke=\"#E05A40\" stroke-width=\"1.4\" stroke-linecap=\"round\"/>\n      <circle cx=\"54\" cy=\"59.5\" r=\"3\" fill=\"#E0B145\" stroke=\"#1C1A18\" stroke-width=\"1.2\"/>"
  },
  "sketchbook": {
    "label": "SKETCH",
    "shell": [
      "#DFB496",
      "#CF9E7C",
      "#B5825F"
    ],
    "ridgeFill": "rgba(36,20,12,0.34)",
    "ridgeHi": "rgba(255,244,234,0.48)",
    "titleBg": "#241F1B",
    "titleFg": "#FAF3E0",
    "art": "\n      <!-- SKETCHBOOK: Cream spiral sketch pad + ochre/vermilion brush stroke + pencil -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#FAF4E4\"/>\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"10\" fill=\"#E9DFC9\"/>\n      <line x1=\"12\" y1=\"38\" x2=\"96\" y2=\"38\" stroke=\"#241F1B\" stroke-width=\"1.4\"/>\n      <circle cx=\"22\" cy=\"33\" r=\"2.2\" fill=\"#241F1B\"/><circle cx=\"34\" cy=\"33\" r=\"2.2\" fill=\"#241F1B\"/>\n      <circle cx=\"46\" cy=\"33\" r=\"2.2\" fill=\"#241F1B\"/><circle cx=\"58\" cy=\"33\" r=\"2.2\" fill=\"#241F1B\"/>\n      <circle cx=\"70\" cy=\"33\" r=\"2.2\" fill=\"#241F1B\"/><circle cx=\"82\" cy=\"33\" r=\"2.2\" fill=\"#241F1B\"/>\n      <path d=\"M22 76 C32 52, 48 80, 62 56 C70 43, 82 52, 86 64\" fill=\"none\" stroke=\"#D95B38\" stroke-width=\"6.5\" stroke-linecap=\"round\"/>\n      <path d=\"M22 76 C32 52, 48 80, 62 56 C70 43, 82 52, 86 64\" fill=\"none\" stroke=\"#241F1B\" stroke-width=\"1.5\" stroke-linecap=\"round\" stroke-dasharray=\"3 4\"/>\n      <g transform=\"translate(65,58) rotate(-35)\">\n        <rect x=\"-4\" y=\"-14\" width=\"8\" height=\"24\" rx=\"1\" fill=\"#E39D2B\" stroke=\"#241F1B\" stroke-width=\"1.4\"/>\n        <polygon points=\"-4,10 4,10 0,18\" fill=\"#F4DFB8\" stroke=\"#241F1B\" stroke-width=\"1.3\" stroke-linejoin=\"round\"/>\n        <polygon points=\"-1.4,15 1.4,15 0,18\" fill=\"#241F1B\"/>\n      </g>"
  },
  "noteschords": {
    "label": "CHORDS",
    "shell": [
      "#8A7A96",
      "#746482",
      "#5D4F6A"
    ],
    "ridgeFill": "rgba(18,12,26,0.40)",
    "ridgeHi": "rgba(242,232,252,0.36)",
    "titleBg": "#1F1A26",
    "titleFg": "#F5EFFA",
    "art": "\n      <!-- NOTES & CHORDS: Warm ivory staff + brass eighth note + mini keyboard -->\n      <rect x=\"12\" y=\"28\" width=\"84\" height=\"63\" fill=\"#292233\"/>\n      <line x1=\"16\" y1=\"40\" x2=\"92\" y2=\"40\" stroke=\"rgba(245,239,250,0.22)\" stroke-width=\"1\"/>\n      <line x1=\"16\" y1=\"48\" x2=\"92\" y2=\"48\" stroke=\"rgba(245,239,250,0.22)\" stroke-width=\"1\"/>\n      <line x1=\"16\" y1=\"56\" x2=\"92\" y2=\"56\" stroke=\"rgba(245,239,250,0.22)\" stroke-width=\"1\"/>\n      <!-- Paired eighth notes -->\n      <path d=\"M36 56 L36 37 L64 33 L64 52\" fill=\"none\" stroke=\"#F1D48A\" stroke-width=\"2.6\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/>\n      <ellipse cx=\"31.5\" cy=\"56.5\" rx=\"5.5\" ry=\"4\" transform=\"rotate(-18 31.5 56.5)\" fill=\"#F1D48A\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <ellipse cx=\"59.5\" cy=\"52.5\" rx=\"5.5\" ry=\"4\" transform=\"rotate(-18 59.5 52.5)\" fill=\"#F1D48A\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <!-- Piano keys along lower edge -->\n      <rect x=\"16\" y=\"66\" width=\"11\" height=\"24\" rx=\"1\" fill=\"#FAF6EE\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <rect x=\"27\" y=\"66\" width=\"11\" height=\"24\" rx=\"1\" fill=\"#FAF6EE\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <rect x=\"38\" y=\"66\" width=\"11\" height=\"24\" rx=\"1\" fill=\"#FAF6EE\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <rect x=\"49\" y=\"66\" width=\"11\" height=\"24\" rx=\"1\" fill=\"#FAF6EE\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <rect x=\"60\" y=\"66\" width=\"11\" height=\"24\" rx=\"1\" fill=\"#FAF6EE\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <rect x=\"71\" y=\"66\" width=\"11\" height=\"24\" rx=\"1\" fill=\"#FAF6EE\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <rect x=\"82\" y=\"66\" width=\"10\" height=\"24\" rx=\"1\" fill=\"#FAF6EE\" stroke=\"#1F1A26\" stroke-width=\"1.2\"/>\n      <rect x=\"23.5\" y=\"66\" width=\"6.5\" height=\"14\" rx=\"1\" fill=\"#241F1B\"/>\n      <rect x=\"34.5\" y=\"66\" width=\"6.5\" height=\"14\" rx=\"1\" fill=\"#241F1B\"/>\n      <rect x=\"56.5\" y=\"66\" width=\"6.5\" height=\"14\" rx=\"1\" fill=\"#241F1B\"/>\n      <rect x=\"67.5\" y=\"66\" width=\"6.5\" height=\"14\" rx=\"1\" fill=\"#241F1B\"/>\n      <rect x=\"78.5\" y=\"66\" width=\"6.5\" height=\"14\" rx=\"1\" fill=\"#241F1B\"/>"
  }
};

  const FALLBACK_SHELLS = [
    { shell: ["#C9B48B", "#B9A174", "#9E875B"], ridgeFill: "rgba(36,31,27,0.30)", ridgeHi: "rgba(255,250,235,0.52)", titleBg: "#241F1B", titleFg: "#FAF3E0", bg: "#FAF4E4", accent: "#D95B38" },
    { shell: ["#81968E", "#6B827A", "#546A63"], ridgeFill: "rgba(18,26,22,0.38)", ridgeHi: "rgba(235,248,242,0.38)", titleBg: "#1D2824", titleFg: "#EFF6F2", bg: "#EFF4F0", accent: "#2ECC71" },
    { shell: ["#A07E78", "#8C6963", "#73534D"], ridgeFill: "rgba(28,16,14,0.38)", ridgeHi: "rgba(255,235,230,0.38)", titleBg: "#261B19", titleFg: "#FAF0EC", bg: "#F9F1ED", accent: "#D95B38" },
    { shell: ["#7C8BA1", "#67778E", "#526178"], ridgeFill: "rgba(16,22,34,0.40)", ridgeHi: "rgba(232,240,255,0.36)", titleBg: "#1B2433", titleFg: "#EFF4FA", bg: "#EEF3FA", accent: "#E39D2B" },
    { shell: ["#9C9472", "#88805E", "#706849"], ridgeFill: "rgba(26,24,14,0.36)", ridgeHi: "rgba(250,248,230,0.40)", titleBg: "#232118", titleFg: "#F7F4E4", bg: "#F6F3E6", accent: "#5B6D91" },
  ];

  function hashStr(s) {
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }

  function escapeXml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function shortLabel(rom) {
    const raw = String(rom.short_title || rom.title || rom.id || "ROM").trim().toUpperCase();
    if (raw.length <= 7) return raw;
    const words = raw.replace(/[^A-Z0-9 ]+/g, " ").trim().split(/\s+/).filter(Boolean);
    if (words.length >= 2) {
      const joined = (words[0].slice(0, 3) + " " + words[1].slice(0, 3)).trim();
      if (joined.length <= 7) return joined;
    }
    return raw.slice(0, 7);
  }

  function matchPreset(rom) {
    const hay = (String(rom.id || "") + " " + String(rom.sku || "") + " " + String(rom.title || "")).toLowerCase();
    if (/\bgtd\b|get-things|todo/.test(hay)) return PRESETS.gtd;
    if (/datbox|\bdbx\b/.test(hay)) return PRESETS.datbox;
    if (/clr[\s._-]*cat|color[\s._-]*cat|palette/.test(hay)) return PRESETS.clrcat;
    if (/1st[\s._-]*col|first[\s._-]*col|\bfc2\b/.test(hay)) return PRESETS.firstcol;
    if (/repreq|reqrep/.test(hay)) return PRESETS.repreq;
    if (/\bfind\b/.test(hay)) return PRESETS.find;
    if (/kronos|timer|clock/.test(hay)) return PRESETS.kronos;
    if (/sketch|\bskb\b|draw/.test(hay)) return PRESETS.sketchbook;
    if (/chord|notes|piano|\bkde\b/.test(hay)) return PRESETS.noteschords;
    return null;
  }

  function makeFallbackArt(rom, pal) {
    const mono = (String(rom.monogram || rom.title || rom.id || "RM").replace(/[^A-Za-z0-9]/g, "").slice(0, 2) || "RM").toUpperCase();
    return `
      <rect x="12" y="28" width="84" height="63" fill="${pal.bg}"/>
      <rect x="12" y="28" width="84" height="11" fill="${pal.accent}"/>
      <line x1="12" y1="39" x2="96" y2="39" stroke="#241F1B" stroke-width="1.5"/>
      <circle cx="54" cy="64" r="19" fill="#FAF6EE" stroke="#241F1B" stroke-width="1.8"/>
      <circle cx="54" cy="64" r="15" fill="none" stroke="${pal.accent}" stroke-width="1.2" stroke-dasharray="3 2"/>
      <text x="54" y="70" text-anchor="middle" fill="#241F1B"
            font-family="'IBM Plex Mono', monospace" font-weight="700" font-size="16" letter-spacing="1">${escapeXml(mono)}</text>
    `;
  }

  function buildPins(goldId) {
    const xs = [18.5, 27.8, 37.1, 46.4, 55.7, 65.0, 74.3, 83.6];
    return xs.map(x =>
      `<rect x="${x}" y="131" width="6.2" height="19" rx="0.8" fill="url(#${goldId})" stroke="#5C3E0A" stroke-width="0.7"/>` +
      `<line x1="${(x + 1.3).toFixed(1)}" y1="132" x2="${(x + 1.3).toFixed(1)}" y2="149" stroke="rgba(255,248,210,0.65)" stroke-width="0.9"/>`
    ).join("");
  }

  function renderCartridgeSvg(rom, uid, opts) {
    const mini = Boolean(opts && opts.mini);
    const preset = matchPreset(rom);
    const fallbackPal = FALLBACK_SHELLS[hashStr(String(rom.id || rom.title || "rom")) % FALLBACK_SHELLS.length];
    const shell = preset ? preset.shell : fallbackPal.shell;
    const ridgeFill = preset ? preset.ridgeFill : fallbackPal.ridgeFill;
    const ridgeHi = preset ? preset.ridgeHi : fallbackPal.ridgeHi;
    const titleBg = preset ? preset.titleBg : fallbackPal.titleBg;
    const titleFg = preset ? preset.titleFg : fallbackPal.titleFg;
    const label = preset ? preset.label : shortLabel(rom);
    const art = preset ? preset.art : makeFallbackArt(rom, fallbackPal);

    const shId = "sh-" + uid;
    const goldId = "gold-" + uid;
    const artId = "art-" + uid;
    const viewBox = mini ? "0 0 108 130" : "0 0 108 154";
    const fontSize = label.length >= 7 ? "13.2" : "14.5";

    const pcbPart = mini ? "" : `
      <path d="M13 125 L95 125 L95 149 Q95 152 92 152 L16 152 Q13 152 13 149 Z" fill="#232920" stroke="#181614" stroke-width="2"/>
      <line x1="15" y1="129.5" x2="93" y2="129.5" stroke="rgba(255,255,255,0.12)" stroke-width="1"/>
      ${buildPins(goldId)}
    `;

    return `<svg viewBox="${viewBox}" width="100%" height="100%" xmlns="http://www.w3.org/2000/svg" shape-rendering="geometricPrecision" aria-hidden="true">
      <defs>
        <linearGradient id="${shId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${shell[0]}"/>
          <stop offset="55%" stop-color="${shell[1]}"/>
          <stop offset="100%" stop-color="${shell[2]}"/>
        </linearGradient>
        <linearGradient id="${goldId}" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#F7DF8D"/>
          <stop offset="48%" stop-color="#D9A634"/>
          <stop offset="100%" stop-color="#9A6C14"/>
        </linearGradient>
        <clipPath id="${artId}">
          <rect x="12" y="28" width="84" height="83" rx="2.5"/>
        </clipPath>
      </defs>
      ${pcbPart}
      <path d="M7 2 L90 2 L106 18 L106 119 Q106 123 102 123 L97 123 L97 128 L11 128 L11 123 L6 123 Q2 123 2 119 L2 7 Q2 2 7 2 Z"
            fill="url(#${shId})" stroke="#241F1B" stroke-width="2.6" stroke-linejoin="round"/>
      <path d="M7 4.4 L89 4.4 L103.5 18.8" fill="none" stroke="rgba(255,255,255,0.52)" stroke-width="1.5" stroke-linecap="round"/>
      <g>
        <rect x="11" y="7.5" width="76" height="2.6" rx="1.2" fill="${ridgeFill}"/>
        <line x1="12" y1="10.6" x2="86" y2="10.6" stroke="${ridgeHi}" stroke-width="1"/>
        <rect x="11" y="13" width="80" height="2.6" rx="1.2" fill="${ridgeFill}"/>
        <line x1="12" y1="16.1" x2="90" y2="16.1" stroke="${ridgeHi}" stroke-width="1"/>
        <rect x="11" y="18.5" width="84" height="2.6" rx="1.2" fill="${ridgeFill}"/>
        <line x1="12" y1="21.6" x2="94" y2="21.6" stroke="${ridgeHi}" stroke-width="1"/>
      </g>
      <line x1="6.5" y1="30" x2="6.5" y2="114" stroke="${ridgeFill}" stroke-width="1.5" stroke-linecap="round"/>
      <line x1="101.5" y1="30" x2="101.5" y2="114" stroke="${ridgeFill}" stroke-width="1.5" stroke-linecap="round"/>
      <rect x="10.5" y="26.5" width="87" height="86" rx="3.2" fill="rgba(20,16,12,0.22)"/>
      <g clip-path="url(#${artId})">
        ${art}
        <rect x="12" y="90.5" width="84" height="20.5" fill="${titleBg}"/>
        <line x1="12" y1="90.5" x2="96" y2="90.5" stroke="#241F1B" stroke-width="1.5"/>
        <text x="54" y="105.4" text-anchor="middle" fill="${titleFg}"
              font-family="'IBM Plex Mono', monospace" font-weight="700" font-size="${fontSize}" letter-spacing="0.8">${escapeXml(label)}</text>
        <rect x="12" y="28" width="84" height="3" fill="rgba(255,255,255,0.18)"/>
      </g>
      <rect x="12" y="28" width="84" height="83" rx="2.5" fill="none" stroke="#241F1B" stroke-width="1.8"/>
      <polygon points="48.5,116.5 59.5,116.5 54,123" fill="${ridgeFill}"/>
      <line x1="49" y1="116" x2="59" y2="116" stroke="${ridgeHi}" stroke-width="0.9"/>
    </svg>`;
  }

  global.RomCartArt = { renderCartridgeSvg, shortLabel };
})(window);
