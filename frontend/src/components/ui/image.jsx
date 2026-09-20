import * as React from "react";

const FALLBACK_IMAGE_URL = "/demo-intersection.svg";

const Image = React.forwardRef(({ src, onError, ...props }, ref) => {
  const [imageSrc, setImageSrc] = React.useState(src || FALLBACK_IMAGE_URL);

  React.useEffect(() => {
    setImageSrc(src || FALLBACK_IMAGE_URL);
  }, [src]);

  return (
    <img
      ref={ref}
      src={imageSrc}
      onError={(event) => {
        if (imageSrc !== FALLBACK_IMAGE_URL) setImageSrc(FALLBACK_IMAGE_URL);
        onError?.(event);
      }}
      {...props}
    />
  );
});

Image.displayName = "Image";

export { Image };
