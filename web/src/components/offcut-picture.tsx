const SCRAPS = [
  "12,20 70,8 88,52 40,70",
  "80,14 150,22 138,66 96,58",
  "30,62 92,56 104,106 22,100",
  "108,62 172,48 184,98 120,110",
  "150,10 190,16 186,46 158,42",
];

export function OffcutPicture({
  photoUrl,
  swatch,
  alt,
  className = "",
}: {
  photoUrl: string | null;
  swatch: string;
  alt: string;
  className?: string;
}) {
  if (photoUrl) {
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={photoUrl} alt={alt} className={`object-cover ${className}`} />;
  }
  return (
    <svg
      role="img"
      aria-label={`${alt} (ilustrasi)`}
      viewBox="0 0 200 120"
      preserveAspectRatio="xMidYMid slice"
      className={`bg-neutral-200 ${className}`}
    >
      {SCRAPS.map((points, i) => (
        <polygon
          key={points}
          points={points}
          fill={swatch}
          fillOpacity={1 - i * 0.08}
          stroke="#00000040"
          strokeDasharray="3 2"
        />
      ))}
    </svg>
  );
}
