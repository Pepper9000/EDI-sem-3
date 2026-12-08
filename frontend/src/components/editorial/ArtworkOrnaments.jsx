import React from 'react'

/**
 * Full-page continuous poster SVG for the public Narrative Homepage.
 * Features the large S-sweeping vermilion ribbon, hollow outline loop corridor,
 * floating highlight spheres, miniature squiggles, concentric rings, and registration marks.
 */
export function HomepageArtworkSVG() {
  return (
    <svg
      viewBox="0 0 1280 2200"
      preserveAspectRatio="xMidYMin slice"
      className="editorial-artwork-svg homepage-artwork-svg"
      aria-hidden="true"
    >
      {/* Sweeping Vermilion-Orange Poster Ribbon across Hero */}
      <path
        d="M 1295 235 C 1100 265, 1020 225, 995 120 C 970 15, 810 15, 745 105 C 680 195, 905 280, 825 360 C 745 440, 620 365, 420 370 C 310 372, 260 405, 340 435"
        fill="none"
        className="art-stroke-accent animate-draw-ribbon art-desktop-only"
        strokeWidth="46"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M 755 115 C 725 165, 755 225, 800 265"
        fill="none"
        className="art-stroke-highlight animate-draw-ribbon art-desktop-only"
        strokeOpacity="0.75"
        strokeWidth="3"
        strokeLinecap="round"
      />
      <path
        d="M 1185 240 C 1220 238, 1250 235, 1275 232"
        fill="none"
        className="art-stroke-highlight animate-draw-ribbon art-desktop-only"
        strokeOpacity="0.75"
        strokeWidth="3"
        strokeLinecap="round"
      />

      {/* Hollow Outline Double-Tube in Chapter 01 -> 02 Open Corridor */}
      <path
        d="M -20 655 C 140 635, 320 640, 425 685 C 495 715, 555 655, 480 615 C 415 580, 385 630, 435 655"
        fill="none"
        className="art-stroke-ink animate-draw-tube art-desktop-only"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d="M -20 685 C 145 665, 315 672, 415 715 C 505 752, 585 665, 495 600 C 425 555, 365 615, 415 670"
        fill="none"
        className="art-stroke-ink animate-draw-tube art-desktop-only"
        strokeWidth="1.6"
        strokeLinecap="round"
      />

      {/* Miniature Vermilion Squiggles in Empty Corridors */}
      <path
        d="M 48 492 C 62 478, 76 508, 92 490 C 106 474, 118 504, 134 488"
        fill="none"
        className="art-stroke-accent art-desktop-only animate-squiggle-drift"
        strokeWidth="4.5"
        strokeLinecap="round"
      />
      <path
        d="M 1110 1355 C 1126 1340, 1142 1372, 1160 1352 C 1178 1332, 1196 1364, 1216 1346"
        fill="none"
        className="art-stroke-accent art-desktop-only animate-squiggle-drift-alt"
        strokeWidth="5"
        strokeLinecap="round"
      />

      {/* Thin Outlined Loop & Subtle Concentric Rings */}
      <g className="art-desktop-only" opacity="0.48">
        <path
          d="M 1100 660 C 1150 635, 1195 675, 1170 715 C 1148 750, 1085 735, 1095 695 C 1105 660, 1165 665, 1195 705"
          fill="none"
          className="art-stroke-ink animate-briefing-drift"
          strokeWidth="1.3"
          strokeLinecap="round"
        />
        <circle cx="1015" cy="1820" r="34" fill="none" className="art-stroke-ink animate-orbital-spin" strokeWidth="1" strokeDasharray="4 4" />
        <circle cx="1015" cy="1820" r="54" fill="none" className="art-stroke-ink animate-orbital-spin-reverse" strokeWidth="0.9" strokeOpacity="0.65" />
      </g>

      {/* Registration Crosshairs & Fine Technical Ticks */}
      <g className="art-stroke-ink animate-crosshair-pulse" strokeWidth="1.1" opacity="0.55">
        <path d="M 72 192 H 88 M 80 184 V 200" />
        <path d="M 552 612 H 566 M 559 605 V 619" />
        <path d="M 1200 1008 H 1214 M 1207 1001 V 1015" />
        <path d="M 96 1465 H 110 M 103 1458 V 1472" />
      </g>

      {/* Floating Vermilion Spheres */}
      <g className="animate-orb-1">
        <circle cx="168" cy="58" r="32" className="art-fill-accent" />
        <path d="M 148 48 A 20 20 0 0 1 167 37" fill="none" className="art-stroke-highlight" strokeWidth="2.5" strokeLinecap="round" />
      </g>
      <g className="animate-orb-2">
        <circle cx="955" cy="305" r="42" className="art-fill-accent" />
        <path d="M 935 322 A 26 26 0 0 0 974 324" fill="none" className="art-stroke-highlight" strokeWidth="3" strokeLinecap="round" />
      </g>
      <g className="animate-orb-3 art-desktop-only">
        <circle cx="615" cy="730" r="28" className="art-fill-accent" />
        <path d="M 600 742 A 18 18 0 0 0 627 744" fill="none" className="art-stroke-highlight" strokeWidth="2.5" strokeLinecap="round" />
      </g>
      <g className="animate-orb-1 art-desktop-only">
        <circle cx="875" cy="745" r="16" className="art-fill-accent" />
        <path d="M 866 741 A 10 10 0 0 1 876 736" fill="none" className="art-stroke-highlight" strokeWidth="2" strokeLinecap="round" />
      </g>
      <g className="animate-orb-2 art-desktop-only">
        <circle cx="1255" cy="1145" r="24" className="art-fill-accent" />
        <path d="M 1242 1155 A 15 15 0 0 0 1266 1157" fill="none" className="art-stroke-highlight" strokeWidth="2.5" strokeLinecap="round" />
      </g>
    </svg>
  )
}

/**
 * Unique asymmetrical vermilion composition for Today's Briefing.
 * Distinct silhouette from the homepage ribbon: thinner upward-sweeping upper-right
 * arch curving around the clock corridor and resolving in an open orbital spiral +
 * disconnected circular stroke, concentric rings, and fine registration marks.
 */
export function BriefingArtworkSVG() {
  return (
    <svg
      viewBox="0 0 1280 340"
      preserveAspectRatio="xMidYMin slice"
      className="editorial-artwork-svg briefing-artwork-svg"
      aria-hidden="true"
    >
      {/* Distinct Upper-Right Vermilion Arch Loop -> Spiral Termination */}
      <path
        d="M 1185 18 C 1110 -8, 1020 14, 998 84 C 976 154, 1054 202, 1106 156 C 1146 120, 1108 58, 1044 86 C 976 116, 914 196, 816 172 C 748 156, 728 92, 782 54 C 824 24, 874 56, 858 98 C 844 132, 804 128, 800 104"
        fill="none"
        className="art-stroke-accent animate-draw-briefing art-desktop-only"
        strokeWidth="24"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {/* Highlight thread along upper arch */}
      <path
        d="M 1038 22 C 1074 8, 1118 10, 1152 24"
        fill="none"
        className="art-stroke-highlight animate-draw-briefing art-desktop-only"
        strokeOpacity="0.72"
        strokeWidth="2"
        strokeLinecap="round"
      />

      {/* Disconnected Circular Stroke & Fine Orbital Loop */}
      <path
        d="M 684 138 A 38 38 0 1 1 742 162"
        fill="none"
        className="art-stroke-accent art-desktop-only animate-briefing-drift"
        strokeWidth="5.5"
        strokeLinecap="round"
        strokeOpacity="0.88"
      />
      <ellipse
        cx="938"
        cy="66"
        rx="42"
        ry="21"
        transform="rotate(-16 938 66)"
        fill="none"
        className="art-stroke-ink art-desktop-only animate-squiggle-drift"
        strokeWidth="1.2"
        strokeOpacity="0.45"
      />

      {/* Concentric Rings & Technical Registration Marks */}
      <g className="art-stroke-ink art-desktop-only" opacity="0.42">
        <circle cx="635" cy="52" r="20" fill="none" className="animate-orbital-spin" strokeWidth="1" strokeDasharray="3 4" />
        <circle cx="635" cy="52" r="32" fill="none" strokeWidth="0.9" />
        <g className="animate-crosshair-pulse">
          <path d="M 629 52 H 641 M 635 46 V 58" strokeWidth="1" />
          <path d="M 974 202 H 988 M 981 195 V 209" strokeWidth="1" />
        </g>
      </g>

      {/* Small Asymmetric Accent Spheres */}
      <g className="animate-orb-1 art-desktop-only">
        <circle cx="566" cy="84" r="16" className="art-fill-accent" />
        <path d="M 557 78 A 10 10 0 0 1 567 72" fill="none" className="art-stroke-highlight" strokeWidth="1.8" strokeLinecap="round" />
      </g>
      <g className="animate-orb-2 art-desktop-only">
        <circle cx="916" cy="148" r="12" className="art-fill-accent" />
        <path d="M 909 153 A 8 8 0 0 0 921 154" fill="none" className="art-stroke-highlight" strokeWidth="1.6" strokeLinecap="round" />
      </g>
    </svg>
  )
}

/**
 * Compact, restrained ornament for secondary authenticated workspace pages.
 */
export function WorkspaceAccentSVG() {
  return (
    <svg
      viewBox="0 0 120 40"
      className="workspace-accent-svg"
      aria-hidden="true"
    >
      <g className="animate-workspace-sphere">
        <circle cx="16" cy="20" r="10" className="art-fill-accent" fillOpacity="0.88" />
        <path d="M 11 16 A 6 6 0 0 1 17 13" fill="none" className="art-stroke-highlight" strokeWidth="1.5" strokeLinecap="round" />
      </g>
      <path d="M 34 22 C 48 10, 62 32, 76 18 C 86 8, 98 22, 108 16" fill="none" className="art-stroke-ink animate-workspace-wave" strokeWidth="1.2" strokeOpacity="0.45" strokeLinecap="round" />
      <path d="M 106 10 H 114 M 110 6 V 14" fill="none" className="art-stroke-ink animate-crosshair-pulse" strokeWidth="1" strokeOpacity="0.55" />
    </svg>
  )
}
