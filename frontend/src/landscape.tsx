// Original login illustration. No dashboard requests or external image hosts.
export function Landscape() {
  return (
    <svg
      className="landscape"
      viewBox="0 0 820 980"
      preserveAspectRatio="xMidYMid slice"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id="sky" x2="0" y2="1">
          <stop stopColor="#0d191e" />
          <stop offset=".34" stopColor="#22453e" />
          <stop offset=".65" stopColor="#a1bc62" />
          <stop offset="1" stopColor="#193b30" />
        </linearGradient>
        <radialGradient id="haze">
          <stop stopColor="#dcff6f" stopOpacity=".82" />
          <stop offset=".5" stopColor="#c6ef61" stopOpacity=".27" />
          <stop offset="1" stopColor="#a1ee52" stopOpacity="0" />
        </radialGradient>
        <linearGradient id="sun" x2="0" y2="1">
          <stop stopColor="#f4ffd0" />
          <stop offset=".64" stopColor="#d6ff75" />
          <stop offset="1" stopColor="#b5ec47" />
        </linearGradient>
        <linearGradient id="lake" x2="0" y2="1">
          <stop stopColor="#80995c" />
          <stop offset=".3" stopColor="#345b47" />
          <stop offset="1" stopColor="#0a171c" />
        </linearGradient>
        <path
          id="pine"
          d="M0 0L-3 15l2 -1 -6 15 3 -2 -5 12 3 -2 -7 13 6 -2 -9 14 6 -2 -9 13 8 -2 -10 15 18 -6v14h6V80l18 6 -11 -16 8 3 -9 -15 5 2 -7 -12 4 1 -7 -13 4 3 -6 -11 4 1 -6 -14 2 1z"
        />
      </defs>
      <path fill="url(#sky)" d="M0 0h820v980H0z" />
      <circle cx="428" cy="451" r="430" fill="url(#haze)" />
      {Array.from({ length: 76 }, (_, n) => (
        <circle
          key={n}
          cx={(n * n * 13) % 817}
          cy={(n * 111) % 429}
          r={n % 4 === 0 ? 1.6 : 0.8}
          fill="white"
          opacity={0.16 + (n % 7) * 0.07}
        />
      ))}
      <g fill="none" stroke="#e0ffa6">
        <path
          opacity=".6"
          d="M544 217l142 -82 -140 83zM136 314l83 -48 -82 49z"
        />
        <circle cx="428" cy="451" r="186" opacity=".21" />
        <circle cx="428" cy="451" r="204" opacity=".1" />
      </g>
      <circle cx="428" cy="451" r="167" fill="url(#sun)" />
      <path
        fill="#d0ed94"
        opacity=".47"
        d="M50 388l197 -4 25 4 61 2H68zM340 401l-130 1 -26 3 138 -1zM518 445l114 -4 67 5 -166 2zM572 432h184l-85 -4z"
      />
      <path
        fill="#8cae65"
        d="M0 472l133 -17 74 40 37 -12 76 41 23 -19 40 19 41 -18 13 5 60 -27 76 38 62 -22 38 18 147 -45v276H0Z"
      />
      <path
        fill="#587e54"
        d="M0 381l53 45 45 14 55 42 21 -10 48 48 49 25 35 -7 90 44 66 -21 38 -25 32 4 87 -80 35 13 24 -19 42 -26 17 -24 83 -39v348H0Z"
      />
      <path
        fill="#7fa361"
        d="M618 460l-47 62 8 -2 -47 20 60 -56zM173 472l26 47 -23 -12 38 27 16 -1 42 12 -51 -28z"
      />
      <path
        fill="#385e48"
        d="M0 340l40 56 26 15 38 70 53 24 48 47 23 3 30 27 52 -2 72 26 67 -8 19 -16 73 -25 43 -3 32 -17 37 -46 15 4 58 -34 39 -44 21 -13 44 -42v326H0z"
      />
      <path
        fill="#24483d"
        d="M0 442l70 36 83 92 62 24 109 13 39 15 53 10 92 -8 37 -16 74 -14 66 -64 41 -14 46 -49 48 -22v219H0Z"
      />
      <path fill="url(#lake)" d="M0 632h820v348H0z" />
      <path
        fill="#d7f284"
        opacity=".59"
        d="M326 633h192l-46 4 -124 -2zM345 640h117l39 2 -126 1zM268 646h176l-76 2zM356 651l126 2 -84 2zM404 660l120 1 -103 3 -52 -1zM332 675l122 -3 -20 3zM370 685l139 2 -103 2zM407 696h47v2h-49zM318 704l103 -1 -4 3zM358 718l135 3 -75 1zM404 732l68 -1 -45 3z"
      />
      <path
        fill="#142e2a"
        d="M0 514l114 61 37 26 56 17 96 36H0zM820 497l-120 94 -38 11 -44 33 -94 13 296 4z"
      />
      {Array.from({ length: 58 }, (_, n) => {
        const x = (n % 29) * 10;
        const h = 16 + ((n * 31) % 38);
        const base = Math.min(646, 559 + x * 0.39);
        return (
          <use
            key={n}
            href="#pine"
            fill="#142e2a"
            transform={`translate(${n < 29 ? x : 820 - x} ${base - h}) scale(${h / 94})`}
          />
        );
      })}
      <path
        fill="#0b1c20"
        d="M0 568l96 58 124 76 98 21 117 64 84 -16 118 -91 183 -111v411H0Z"
      />
      {Array.from({ length: 74 }, (_, n) => {
        const side = n % 2,
          x = n * 5;
        const height = (401 - x) * (0.19 + ((n * 73) % 61) / 75);
        return (
          <use
            key={n}
            href="#pine"
            fill={n % 3 === 0 ? "#09171b" : "#0b1c20"}
            transform={`translate(${side ? 820 - x : x} ${632 + x * 0.48 - height}) scale(${height / 94})`}
          />
        );
      })}
      <path
        fill="#081215"
        d="M0 685l154 62 78 46 86 31 146 9 94 -22 98 -84 164 -22v275H0z"
      />
      <g fill="#071013">
        <use href="#pine" transform="translate(52 309) scale(6.7)" />
        <use href="#pine" transform="translate(129 579) scale(2.7)" />
        <use href="#pine" transform="translate(717 496) scale(4.5)" />
        <use href="#pine" transform="translate(807 351) scale(6)" />
      </g>
    </svg>
  );
}
