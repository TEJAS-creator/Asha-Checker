/**
 * Client-side blur detection using HTML5 Canvas + 2D Laplacian variance.
 * Downscales large images to max 640px for fast, consistent mobile computation.
 */
export const BLUR_VARIANCE_THRESHOLD = 95;

export function analyzeImageBlur(file, threshold = BLUR_VARIANCE_THRESHOLD) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    const objectUrl = URL.createObjectURL(file);

    img.onload = () => {
      try {
        const maxDim = 640;
        const scale = Math.min(1, maxDim / Math.max(img.width, img.height));
        const width = Math.max(16, Math.round(img.width * scale));
        const height = Math.max(16, Math.round(img.height * scale));

        const canvas = document.createElement("canvas");
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        ctx.drawImage(img, 0, 0, width, height);

        const { data } = ctx.getImageData(0, 0, width, height);
        const gray = new Float32Array(width * height);
        for (let i = 0; i < width * height; i++) {
          const r = data[i * 4];
          const g = data[i * 4 + 1];
          const b = data[i * 4 + 2];
          gray[i] = 0.299 * r + 0.587 * g + 0.114 * b;
        }

        // Compute 3x3 discrete Laplacian: [0,1,0; 1,-4,1; 0,1,0]
        let sum = 0;
        let sumSq = 0;
        let count = 0;

        for (let y = 1; y < height - 1; y++) {
          for (let x = 1; x < width - 1; x++) {
            const idx = y * width + x;
            const lap =
              gray[idx - width] +
              gray[idx - 1] -
              4 * gray[idx] +
              gray[idx + 1] +
              gray[idx + width];
            sum += lap;
            sumSq += lap * lap;
            count++;
          }
        }

        const mean = count > 0 ? sum / count : 0;
        const variance = count > 0 ? sumSq / count - mean * mean : 0;

        URL.revokeObjectURL(objectUrl);
        resolve({
          variance: Math.round(variance * 10) / 10,
          threshold,
          isBlurred: variance < threshold,
          width: img.width,
          height: img.height,
        });
      } catch (err) {
        URL.revokeObjectURL(objectUrl);
        reject(err);
      }
    };

    img.onerror = () => {
      URL.revokeObjectURL(objectUrl);
      reject(new Error("Could not decode image for blur check."));
    };

    img.src = objectUrl;
  });
}
