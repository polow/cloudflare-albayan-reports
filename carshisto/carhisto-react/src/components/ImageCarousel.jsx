import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import './ImageCarousel.css';

const MAX_IMAGES = 16;

const cleanImageUrl = (value) => {
  if (typeof value !== 'string') return '';
  return value.trim();
};

// The database is the source of truth:
// imageL* = low-resolution preview (Copart _ful)
// imageH* = high-resolution image (Copart _hrs)
// Do not synthesize _O/_hrs/_ful URLs; some lots do not have every variant.
const buildImageSlides = (car) => (
  Array.from({ length: MAX_IMAGES }, (_, index) => {
    const lowUrl = cleanImageUrl(car?.[`imageL${index + 1}`]);
    const highUrl = cleanImageUrl(car?.[`imageH${index + 1}`]);
    const isCopart = String(car?.auction || '').toLowerCase() === 'copart';
    const originalUrl = isCopart
      ? cleanImageUrl(car?.[`imageO${index + 1}`])
      : '';

    if (!lowUrl && !highUrl) return null;

    const previewUrl = lowUrl || highUrl;
    const hasDistinctHigh = Boolean(highUrl && highUrl !== previewUrl);

    return {
      type: 'image',
      key: `image-${index + 1}-${previewUrl}-${highUrl}`,
      slot: index + 1,
      previewUrl,
      originalUrl,
      // If the preview fails, try the high-quality URL once.
      fallbackUrl: hasDistinctHigh ? highUrl : '',
      // If the preview succeeds, upgrade it in the background.
      upgradeUrl: hasDistinctHigh ? highUrl : '',
    };
  }).filter(Boolean)
);

const ImageCarousel = ({ car }) => {
  const { i18n } = useTranslation();
  const isArabic = i18n.language?.startsWith('ar');
  const carKey = String(car?.id ?? car?.vin ?? car?.lot_number ?? 'car');

  const imageSlides = useMemo(() => buildImageSlides(car), [car]);
  const hasVideo = Boolean(
    typeof car?.video_url === 'string' && car.video_url.trim()
  );
  const videoUrl = hasVideo ? car.video_url.trim() : '';

  const slides = useMemo(() => (
    hasVideo
      ? [...imageSlides, { type: 'video', key: `video-${videoUrl}`, src: videoUrl }]
      : imageSlides
  ), [hasVideo, imageSlides, videoUrl]);

  const imageCount = imageSlides.length;
  const videoIndex = imageCount;

  const [currentIndex, setCurrentIndex] = useState(0);
  const [activeImage, setActiveImage] = useState(null);
  const [pendingImage, setPendingImage] = useState(null);
  const [failedSlideKey, setFailedSlideKey] = useState(null);
  const [showOriginal, setShowOriginal] = useState(false);

  const currentIndexRef = useRef(0);
  const pendingImageRef = useRef(null);

  const updatePendingImage = useCallback((nextImage) => {
    pendingImageRef.current = nextImage;
    setPendingImage(nextImage);
  }, []);

  const safeCurrentIndex = slides.length
    ? Math.min(currentIndex, slides.length - 1)
    : 0;
  const slide = slides[safeCurrentIndex] || null;
  const isVideoSlide = slide?.type === 'video';

  // Keep the ref in sync during render so late image events from an old slide
  // cannot replace the photo selected most recently by the visitor.
  currentIndexRef.current = safeCurrentIndex;

  // Reset image state when the visitor opens a different auction record.
  useEffect(() => {
    currentIndexRef.current = 0;
    setCurrentIndex(0);
    setActiveImage(null);
    setFailedSlideKey(null);
    setShowOriginal(false);
    updatePendingImage(null);
  }, [carKey, updatePendingImage]);

  // Request the selected slide through a real <img> element. Keeping the
  // pending element in the DOM avoids preloading a URL with Image() and then
  // requesting the same URL again when it becomes visible.
  useEffect(() => {
    if (!slide || isVideoSlide) {
      updatePendingImage(null);
      return undefined;
    }

    const request = {
      key: `${carKey}:${safeCurrentIndex}:${slide.key}:preview`,
      carKey,
      index: safeCurrentIndex,
      slideKey: slide.key,
      src: showOriginal && slide.originalUrl ? slide.originalUrl : slide.previewUrl,
      phase: showOriginal && slide.originalUrl ? 'original' : 'preview',
      fallbackUrl: showOriginal && slide.originalUrl ? slide.previewUrl : slide.fallbackUrl,
      upgradeUrl: showOriginal && slide.originalUrl ? '' : slide.upgradeUrl,
    };

    setFailedSlideKey(null);
    updatePendingImage(request);

    return () => {
      if (pendingImageRef.current?.key === request.key) {
        updatePendingImage(null);
      }
    };
  }, [carKey, safeCurrentIndex, slide, isVideoSlide, showOriginal, updatePendingImage]);

  const handleCandidateLoad = useCallback((request) => {
    if (
      pendingImageRef.current?.key !== request.key ||
      currentIndexRef.current !== request.index
    ) {
      return;
    }

    // Promote the already-loaded DOM image. React keeps the element because
    // its key is unchanged; it does not create a second request for this URL.
    setActiveImage(request);
    setFailedSlideKey(null);

    if (request.phase === 'preview' && request.upgradeUrl && request.upgradeUrl !== request.src) {
      updatePendingImage({
        ...request,
        key: `${request.key}:upgrade`,
        src: request.upgradeUrl,
        phase: 'upgrade',
        fallbackUrl: '',
        upgradeUrl: '',
      });
    } else {
      updatePendingImage(null);
    }
  }, [updatePendingImage]);

  const handleCandidateError = useCallback((request) => {
    if (
      pendingImageRef.current?.key !== request.key ||
      currentIndexRef.current !== request.index
    ) {
      return;
    }

    // A missing _ful/low image can fall back to the database's H/high URL.
    if (request.phase === 'preview' && request.fallbackUrl && request.fallbackUrl !== request.src) {
      updatePendingImage({
        ...request,
        key: `${request.key}:fallback`,
        src: request.fallbackUrl,
        phase: 'fallback',
        fallbackUrl: '',
        upgradeUrl: '',
      });
      return;
    }

    // If only the high-quality upgrade fails, retain the working preview.
    if (request.phase === 'upgrade') {
      updatePendingImage(null);
      return;
    }

    // Both supplied URLs failed (or the only supplied URL failed). Do not show
    // a broken-image icon or download a large placeholder from the server.
    updatePendingImage(null);
    setFailedSlideKey(request.slideKey);
    setActiveImage((previous) => (
      previous?.carKey === carKey && previous.index === request.index
        ? null
        : previous
    ));
  }, [carKey, updatePendingImage]);

  const handleActiveImageError = useCallback((image) => {
    setActiveImage((previous) => (
      previous?.key === image.key ? null : previous
    ));
    if (currentIndexRef.current === image.index) {
      setFailedSlideKey(image.slideKey);
    }
  }, []);

  const navigateTo = useCallback((requestedIndex) => {
    if (!slides.length) return;

    const nextIndex = (requestedIndex + slides.length) % slides.length;
    currentIndexRef.current = nextIndex;
    setShowOriginal(false);
    setFailedSlideKey(null);
    setCurrentIndex(nextIndex);
  }, [slides]);

  const prevImage = useCallback(() => {
    navigateTo(safeCurrentIndex - 1);
  }, [navigateTo, safeCurrentIndex]);

  const nextImage = useCallback(() => {
    navigateTo(safeCurrentIndex + 1);
  }, [navigateTo, safeCurrentIndex]);

  // Auto-rotate only after the selected photo (including its available
  // high-quality upgrade) has settled. Never auto-select the video slide.
  useEffect(() => {
    const selectedImageIsReady = (
      activeImage?.carKey === carKey &&
      activeImage.index === safeCurrentIndex
    );

    if (
      imageCount <= 1 ||
      isVideoSlide ||
      pendingImage ||
      !selectedImageIsReady
    ) {
      return undefined;
    }

    const timer = window.setTimeout(() => {
      navigateTo(safeCurrentIndex >= imageCount - 1 ? 0 : safeCurrentIndex + 1);
    }, 10000);

    return () => window.clearTimeout(timer);
  }, [
    activeImage,
    carKey,
    imageCount,
    isVideoSlide,
    navigateTo,
    pendingImage,
    safeCurrentIndex,
  ]);

  if (slides.length === 0) {
    return <p>{isArabic ? 'لا توجد صور متاحة' : 'No images available'}</p>;
  }

  const currentSlideFailed = Boolean(
    !isVideoSlide && slide && failedSlideKey === slide.key
  );
  const canKeepActiveImage = Boolean(
    activeImage?.carKey === carKey && !currentSlideFailed
  );
  const isLoadingCurrentImage = Boolean(
    !isVideoSlide && pendingImage?.carKey === carKey && pendingImage.index === safeCurrentIndex
  );
  const nextPreviewUrl = imageCount > 1 && !isVideoSlide
    ? imageSlides[(safeCurrentIndex + 1) % imageCount]?.previewUrl
    : '';

  // Keep active and pending images together in the same keyed list. When a
  // pending image loads, its DOM node moves into the active position instead
  // of being destroyed and recreated (avoids a second download).
  const renderedImages = [
    ...(canKeepActiveImage ? [{ ...activeImage, displayRole: 'active' }] : []),
    ...(isLoadingCurrentImage ? [{ ...pendingImage, displayRole: 'pending' }] : []),
  ];

  return (
    <div className="carousel-container" dir={isArabic ? 'rtl' : 'ltr'}>
      {nextPreviewUrl && nextPreviewUrl !== activeImage?.src && (
        <link rel="preload" as="image" href={nextPreviewUrl} fetchpriority="low" />
      )}
      {slides.length > 1 && (
        <button
          type="button"
          className="nav prev"
          onClick={prevImage}
          aria-label={isArabic ? 'الصورة السابقة' : 'Previous gallery item'}
        >
          &lt;
        </button>
      )}

      <div className="carousel-wrapper" aria-busy={!isVideoSlide && (isLoadingCurrentImage || currentSlideFailed)}>
        {!isVideoSlide && slide?.originalUrl && (
          <button
            type="button"
            className={`carousel-quality-toggle${showOriginal ? ' active' : ''}`}
            onClick={() => setShowOriginal((value) => !value)}
            aria-pressed={showOriginal}
            aria-label={showOriginal
              ? (isArabic ? 'عرض الجودة العادية' : 'Show standard image quality')
              : (isArabic ? 'عرض الصورة الأصلية عالية الجودة' : 'Show original HD image')}
          >
            {showOriginal ? 'Standard' : 'HD'}
          </button>
        )}
        {isVideoSlide ? (
          <video
            key={slide.src}
            className="carousel-video"
            controls
            playsInline
            preload="metadata"
            aria-label={isArabic ? 'فيديو المحرك' : 'Vehicle engine video'}
          >
            <source src={slide.src} type="video/mp4" />
            {isArabic ? 'متصفحك لا يدعم تشغيل الفيديو.' : 'Your browser does not support video playback.'}
          </video>
        ) : (
          <>
            {renderedImages.map((image) => (
              <img
                key={image.key}
                src={image.src}
                alt={image.displayRole === 'active'
                  ? (isArabic ? `صورة المركبة ${image.index + 1}` : `Vehicle view ${image.index + 1}`)
                  : ''}
                aria-hidden={image.displayRole === 'pending' ? 'true' : undefined}
                className={`carousel-image ${image.displayRole === 'active' ? 'is-active' : 'is-pending'}`}
                onLoad={() => {
                  if (image.displayRole === 'pending') handleCandidateLoad(image);
                }}
                onError={() => {
                  if (image.displayRole === 'pending') handleCandidateError(image);
                  else handleActiveImageError(image);
                }}
                loading="eager"
                decoding="async"
                fetchPriority={image.phase === 'preview' && image.index === 0 ? 'high' : 'auto'}
                draggable="false"
              />
            ))}

            {!canKeepActiveImage && !currentSlideFailed && (
              <div className="carousel-skeleton" aria-hidden="true">
                <span className="carousel-skeleton-mark" />
              </div>
            )}

            {currentSlideFailed && (
              <div className="carousel-unavailable" role="status">
                {isArabic ? 'الصورة غير متاحة' : 'Image unavailable'}
              </div>
            )}

            {isLoadingCurrentImage && canKeepActiveImage && (
              <span className="carousel-loading" role="status">
                {pendingImage.phase === 'upgrade'
                  ? (isArabic ? 'جارٍ تحسين جودة الصورة...' : 'Improving image quality...')
                  : (isArabic ? 'جارٍ تحميل الصورة...' : 'Loading image...')}
              </span>
            )}
          </>
        )}
      </div>

      {slides.length > 1 && (
        <button
          type="button"
          className="nav next"
          onClick={nextImage}
          aria-label={isArabic ? 'الصورة التالية' : 'Next gallery item'}
        >
          &gt;
        </button>
      )}

      <div className="carousel-footer">
        <span className="carousel-position" aria-live="polite">
          {isVideoSlide
            ? (isArabic ? 'فيديو المحرك' : 'Vehicle engine video')
            : (isArabic
                ? `الصورة ${safeCurrentIndex + 1} من ${imageCount}`
                : `Image ${safeCurrentIndex + 1} of ${imageCount}`)}
        </span>

        {hasVideo && (
          <button
            type="button"
            className={`carousel-video-shortcut${isVideoSlide ? ' active' : ''}`}
            onClick={() => navigateTo(videoIndex)}
            disabled={isVideoSlide}
            aria-pressed={isVideoSlide}
          >
            {isVideoSlide
              ? (isArabic ? '▶ تم اختيار فيديو المحرك' : '▶ Engine video selected')
              : (isArabic ? '▶ مشاهدة فيديو المحرك' : '▶ Watch engine video')}
          </button>
        )}
      </div>
    </div>
  );
};

export default ImageCarousel;
