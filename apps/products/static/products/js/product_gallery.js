// apps/products/static/products/js/product_gallery.js

/* =======================================
    JAVASCRIPT ГАЛЕРЕИ + LIGHTBOX
=======================================  */

document.addEventListener("DOMContentLoaded", function () {

    // =========================
    // Элементы
    // =========================
    const mainImage = document.getElementById("main-image");
    const thumbs = document.querySelectorAll(".gallery-thumb-vertical");
    const currentPhoto = document.getElementById("current-photo");
    const totalPhotos = document.getElementById("total-photos");

    const lightbox = document.getElementById("lightbox");
    const photoLinks = Array.from(document.querySelectorAll("[data-gallery-photo]"));
    const isDialog = lightbox?.tagName === "DIALOG";
    const lightboxImage = document.getElementById("lightbox-image");
    const lightboxCurrent = document.getElementById("lightbox-current");
    const lightboxTotal = document.getElementById("lightbox-total");
    const lightboxThumbs = document.getElementById("lightbox-thumbs");
    const lightboxClose = document.querySelector(".lightbox-close");
    const lightboxPrev = document.querySelector(".lightbox-prev");
    const lightboxNext = document.querySelector(".lightbox-next");

    let currentIndex = 0;
    let imageList = [];

    // =========================
    // Проверка наличия главного изображения
    // =========================
    if (!lightbox || (!mainImage && (!photoLinks.length || !lightbox.showModal))) {
        return;
    }

    // =========================
    // Формируем список изображений
    // =========================
    if (photoLinks.length) {
        imageList = photoLinks.map(link => ({
            src: link.href,
            alt: link.querySelector("img").alt
        }));
    } else if (thumbs.length > 0) {
        // Если есть миниатюры — используем их
        thumbs.forEach(function(thumb) {
            imageList.push({
                src: thumb.dataset.full || thumb.src,
                alt: thumb.alt || "Фото товара"
            });
        });
    } else if (mainImage.src) {
        // Если миниатюр нет, но есть главное фото — создаём одно изображение
        imageList.push({
            src: mainImage.src,
            alt: mainImage.alt || "Фото товара"
        });
        // Создаём виртуальную миниатюру для отображения (скрытую)
        const virtualThumb = document.createElement('img');
        virtualThumb.src = mainImage.src;
        virtualThumb.dataset.full = mainImage.src;
        virtualThumb.alt = mainImage.alt || "Фото товара";
        virtualThumb.className = 'gallery-thumb-vertical active';
        virtualThumb.style.display = 'none';
        // Добавляем в DOM, чтобы JS мог её найти
        const container = document.querySelector('.gallery-thumbs-vertical');
        if (container) {
            container.appendChild(virtualThumb);
        }
        // Обновляем список thumbs
        document.querySelectorAll(".gallery-thumb-vertical");
    }

    // Если нет изображений — выходим
    if (imageList.length === 0) {
        return;
    }

    // =========================
    // Обновление счётчика
    // =========================
    function updateCounter() {
        if (currentPhoto) {
            currentPhoto.textContent = currentIndex + 1;
        }
        if (lightboxCurrent) {
            lightboxCurrent.textContent = currentIndex + 1;
        }
        if (totalPhotos) {
            totalPhotos.textContent = imageList.length;
        }
        if (lightboxTotal) {
            lightboxTotal.textContent = imageList.length;
        }
    }

    // =========================
    // Переключение главного изображения
    // =========================
    function showImage(index) {
        if (index < 0) index = imageList.length - 1;
        if (index >= imageList.length) index = 0;
        currentIndex = index;

        // Обновляем активную миниатюру (если есть)
        const allThumbs = document.querySelectorAll(".gallery-thumb-vertical");
        if (allThumbs.length > 0) {
            allThumbs.forEach(t => t.classList.remove("active"));
            if (allThumbs[index]) {
                allThumbs[index].classList.add("active");
            }
        }

        const imgData = imageList[index];
        if (imgData) {
            mainImage.src = imgData.src;
            mainImage.alt = imgData.alt;
        }

        updateCounter();
    }

    // =========================
    // Открытие лайтбокса
    // =========================
    function openLightbox(index) {
        if (index < 0) index = imageList.length - 1;
        if (index >= imageList.length) index = 0;
        currentIndex = index;

        const imgData = imageList[index];
        if (imgData) {
            lightboxImage.src = imgData.src;
            lightboxImage.alt = imgData.alt;
        }
        updateCounter();
        renderLightboxThumbs();
        if (isDialog) {
            if (!lightbox.open) lightbox.showModal();
        } else {
            lightbox.classList.add("show");
            document.body.style.overflow = "hidden";
        }
    }

    // =========================
    // Закрытие лайтбокса
    // =========================
    function closeLightbox() {
        if (isDialog) {
            lightbox.close();
        } else {
            lightbox.classList.remove("show");
            document.body.style.overflow = "";
        }
    }


    // =========================
    // Рендер миниатюр внутри лайтбокса
    // =========================
    function renderLightboxThumbs() {
        const restoreThumbnailFocus = isDialog && lightboxThumbs.contains(document.activeElement);
        lightboxThumbs.innerHTML = "";

        // Если всего одно фото — не показываем миниатюры в лайтбоксе
        if (imageList.length <= 1) {
            lightboxThumbs.style.display = 'none';
            return;
        }

        lightboxThumbs.style.display = 'flex';

        imageList.forEach(function(imgData, index) {
            const img = document.createElement("img");
            img.src = imgData.src;
            img.className = "lightbox-thumb";
            if (index === currentIndex) {
                img.classList.add("active");
            }

            img.addEventListener("click", function (e) {
                if (isDialog) return;
                e.stopPropagation();
                currentIndex = index;
                lightboxImage.src = imageList[index].src;
                lightboxImage.alt = imageList[index].alt;
                updateCounter();
                renderLightboxThumbs();
            });

            if (isDialog) {
                const button = document.createElement("button");
                button.type = "button";
                button.setAttribute("aria-label", imgData.alt);
                button.setAttribute("aria-current", index === currentIndex ? "true" : "false");
                button.appendChild(img);
                button.addEventListener("click", function () {
                    openLightbox(index);
                });
                lightboxThumbs.appendChild(button);
            } else {
                lightboxThumbs.appendChild(img);
            }
        });
        if (restoreThumbnailFocus) lightboxThumbs.children[currentIndex].focus();
    }

    // =========================
    // Обработчики событий
    // =========================

    // Клик по миниатюре – переключение главного изображения
    const allThumbs = document.querySelectorAll(".gallery-thumb-vertical");
    if (allThumbs.length > 0) {
        allThumbs.forEach(function(thumb, index) {
            thumb.addEventListener("click", function (e) {
                e.preventDefault();
                showImage(index);
            });
        });
    }

    // Стрелки переключения фото
    const prevBtn = document.getElementById('prev-image-btn');
    const nextBtn = document.getElementById('next-image-btn');

    if (prevBtn) {
        prevBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            showImage(currentIndex - 1);
        });
    }

    if (nextBtn) {
        nextBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            showImage(currentIndex + 1);
        });
    }

    // Клик по главному изображению – открытие лайтбокса
    mainImage?.addEventListener("click", function () {
        openLightbox(currentIndex);
    });
    photoLinks.forEach(function (link, index) {
        link.addEventListener("click", function (event) {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            openLightbox(index);
        });
    });

    // Крестик закрытия
    if (lightboxClose) {
        lightboxClose.addEventListener("click", function (e) {
            e.stopPropagation();
            closeLightbox();
        });
    }

    // Стрелки в лайтбоксе
    if (lightboxPrev && lightboxNext) {
        lightboxPrev.addEventListener("click", function (e) {
            e.stopPropagation();
            openLightbox(currentIndex - 1);
        });

        lightboxNext.addEventListener("click", function (e) {
            e.stopPropagation();
            openLightbox(currentIndex + 1);
        });
    }

    // Закрытие по клику на фон
    lightbox.addEventListener("click", function (e) {
        if (e.target === lightbox) {
            closeLightbox();
        }
    });

    // Клавиши
    document.addEventListener("keydown", function (e) {
        if (isDialog ? lightbox.open : lightbox.classList.contains("show")) {
            if (e.key === "Escape") {
                if (!isDialog) closeLightbox();
            } else if (e.key === "ArrowLeft") {
                openLightbox(currentIndex - 1);
            } else if (e.key === "ArrowRight") {
                openLightbox(currentIndex + 1);
            }
        } else {
            if (mainImage && imageList.length > 1) {
                if (e.key === "ArrowLeft") {
                    showImage(currentIndex - 1);
                } else if (e.key === "ArrowRight") {
                    showImage(currentIndex + 1);
                }
            }
        }
    });

    // =========================
    // Инициализация
    // =========================
    // Определяем активную миниатюру
    if (!mainImage) return;
    const activeThumb = document.querySelector(".gallery-thumb-vertical.active");
    if (activeThumb) {
        const allThumbsArray = Array.from(document.querySelectorAll(".gallery-thumb-vertical"));
        const activeIndex = allThumbsArray.indexOf(activeThumb);
        if (activeIndex !== -1 && activeIndex < imageList.length) {
            showImage(activeIndex);
        } else {
            showImage(0);
        }
    } else {
        showImage(0);
    }

});