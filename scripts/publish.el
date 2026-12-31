;;; publish.el --- experimental smolweb build pipeline (org -> HTML)  -*- lexical-binding: t; -*-
;; Run with: emacs --batch -Q -l scripts/publish.el

(require 'ox-publish)
(require 'ox-html)
(require 'url-util)
(require 'time-date)
(require 'subr-x)
(require 'seq)

(defconst alvar/site-root
  (expand-file-name ".." (file-name-directory (or load-file-name buffer-file-name))))
(defconst alvar/org-dir (expand-file-name "org" alvar/site-root))
(defconst alvar/public-dir (expand-file-name "public" alvar/site-root))
(defconst alvar/base-url "https://alvarmaciel.github.io")

;;; Denote filename helpers (DATE--slug__tags.org)

(defun alvar/denote-slug (filename)
  (let ((base (file-name-base filename)))
    (if (string-match "--\\([^_]+\\)" base) (match-string 1 base) base)))

(defun alvar/denote-date (filename)
  (let ((base (file-name-base filename)))
    (when (string-match "^\\([0-9]\\{4\\}\\)\\([0-9]\\{2\\}\\)\\([0-9]\\{2\\}\\)T" base)
      (format "%s-%s-%s" (match-string 1 base) (match-string 2 base) (match-string 3 base)))))

(defun alvar/output-basename (filename)
  (alvar/denote-slug filename))

;;; Org keyword parsing (front matter as #+KEYWORD: value)

(defun alvar/org-file-keywords (file)
  "Alist of (UPCASED-KEYWORD . list-of-values), values in file order."
  (let (result)
    (with-temp-buffer
      (insert-file-contents file)
      (goto-char (point-min))
      (while (re-search-forward "^#\\+\\([[:alpha:]_]+\\):[ \t]*\\(.*\\)$" nil t)
        (let ((key (upcase (match-string 1)))
              (val (string-trim (match-string 2))))
          (push val (alist-get key result nil nil #'string=)))))
    (dolist (pair result) (setcdr pair (nreverse (cdr pair))))
    result))

(defun alvar/kw (kw-alist key &optional default)
  (or (car (cdr (assoc key kw-alist))) default))

(defun alvar/kw-tags (kw-alist)
  (let ((v (alvar/kw kw-alist "FILETAGS")))
    (when v (seq-filter (lambda (s) (> (length s) 0)) (split-string v ":")))))

;;; Config estática, leída como front matter de org/index.org y org/podcast.org
;;; en vez de hardcodeada acá -- así se edita como cualquier otra nota.

(defconst alvar/site-config (alvar/org-file-keywords (expand-file-name "index.org" alvar/org-dir)))
(defconst alvar/site-title (alvar/kw alvar/site-config "TITLE" "Alvar Maciel"))
(defconst alvar/site-description (alvar/kw alvar/site-config "DESCRIPTION" ""))

(defconst alvar/podcast-config (alvar/org-file-keywords (expand-file-name "podcast.org" alvar/org-dir)))
(defconst alvar/podcast-title (alvar/kw alvar/podcast-config "TITLE" "Podcast"))
(defconst alvar/podcast-author (alvar/kw alvar/podcast-config "AUTHOR" "Alvar"))
(defconst alvar/podcast-owner-email (alvar/kw alvar/podcast-config "OWNER_EMAIL" "alvarmaciel@gmail.com"))
(defconst alvar/podcast-category (alvar/kw alvar/podcast-config "CATEGORY" "Technology"))
(defconst alvar/podcast-explicit (alvar/kw alvar/podcast-config "EXPLICIT" "no"))
(defconst alvar/podcast-image
  (let ((img (alvar/kw alvar/podcast-config "IMAGE")))
    (when img (concat alvar/base-url "/" img))))
(defconst alvar/podcast-description (alvar/kw alvar/podcast-config "DESCRIPTION" ""))

;;; archiveaudio: link type -> Archive.org iframe embed

(defun alvar/archiveaudio-export (path _desc backend _info)
  (when (org-export-derived-backend-p backend 'html)
    (let ((id (url-hexify-string path)))
      (format (concat "<div class=\"archive-audio-player\">"
                       "<iframe src=\"https://archive.org/embed/%s\" width=\"100%%\" height=\"60\" "
                       "frameborder=\"0\" allowfullscreen loading=\"lazy\" "
                       "title=\"Reproductor de Archive.org\"></iframe>"
                       "<p class=\"archive-audio-link\">"
                       "<a href=\"https://archive.org/details/%s\" target=\"_blank\" rel=\"noopener noreferrer\">"
                       "Ver en Archive.org</a></p></div>")
              id id))))

(org-link-set-parameters "archiveaudio" :export #'alvar/archiveaudio-export)

;;; HTML shell: minimal, semantic, no JS

;; PREFIX es la ruta relativa hacia la raíz de public/ desde donde vive la
;; página ("../" para notas y páginas de sección, un nivel bajo public/;
;; "" para la home, que vive en public/ directamente). Se usan hrefs a
;; index.html explícitos (no "posts/") para que funcione igual abierto como
;; archivo local (file://) o servido por un HTTP server.

(defun alvar/head-html (prefix)
  (concat "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'self'; frame-src https://archive.org;\">\n"
          "<meta name=\"color-scheme\" content=\"light dark\">\n"
          (format "<link rel=\"stylesheet\" href=\"%sstyle.css\">\n" prefix)
          (format "<link rel=\"alternate\" type=\"application/rss+xml\" title=\"Posts\" href=\"%sposts/rss.xml\">\n" prefix)
          (format "<link rel=\"alternate\" type=\"application/rss+xml\" title=\"Lento es Normal\" href=\"%spodcast/rss.xml\">" prefix)))

(defun alvar/nav-html (prefix)
  (concat "<header><nav><ul>"
          (format "<li><a href=\"%sindex.html\">Inicio</a></li>" prefix)
          (format "<li><a href=\"%sposts/index.html\">Posts</a></li>" prefix)
          (format "<li><a href=\"%sbio/index.html\">Bio</a></li>" prefix)
          (format "<li><a href=\"%spodcast/index.html\">%s</a></li>" prefix (alvar/xml-escape alvar/podcast-title))
          "</ul></nav></header>"))

(defun alvar/footer-html (prefix &optional date)
  (concat "<footer>"
          (if date (format "<p>Publicado: %s</p>" date) "")
          (format "<p><a href=\"%sposts/rss.xml\">RSS posts</a> &middot; <a href=\"%spodcast/rss.xml\">RSS podcast</a></p>"
                  prefix prefix)
          "</footer>"))

;; org-html-head es un string fijo por proyecto: todas las notas viven un
;; nivel bajo public/, así que siempre usan prefix "../".
(defconst alvar/html-head (alvar/head-html "../"))

(defun alvar/html-preamble (_info) (alvar/nav-html "../"))

(defun alvar/html-postamble (info)
  (let* ((file (plist-get info :input-file))
         (date (and file (alvar/denote-date file))))
    (alvar/footer-html "../" date)))

(defun alvar/html-page (prefix title body-html)
  "Página HTML standalone (home / índices de sección), con el mismo shell que las notas."
  (concat "<!DOCTYPE html>\n<html lang=\"es\">\n<head>\n"
          "<meta charset=\"utf-8\">\n"
          "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
          "<title>" (alvar/xml-escape title) "</title>\n"
          (alvar/head-html prefix) "\n</head>\n<body>\n"
          "<div id=\"preamble\" class=\"status\">" (alvar/nav-html prefix) "</div>\n"
          "<div id=\"content\" class=\"content\">\n<header><h1 class=\"title\">"
          (alvar/xml-escape title) "</h1></header>\n" body-html "\n</div>\n"
          "<div id=\"postamble\" class=\"status\">" (alvar/footer-html prefix) "</div>\n"
          "</body>\n</html>\n"))

(setq org-html-doctype "html5"
      org-html-html5-fancy t
      org-html-head-include-default-style nil
      org-html-head-include-scripts nil
      org-html-preamble #'alvar/html-preamble
      org-html-postamble #'alvar/html-postamble
      org-export-default-language "es"
      org-export-with-toc nil
      org-export-with-section-numbers nil
      org-export-with-author nil
      org-export-time-stamp-file nil)

;;; Publishing function: export then rename Denote name -> clean URL

(defun alvar/publish-to-html (plist filename pub-dir)
  (let* ((clean (expand-file-name (concat (alvar/output-basename filename) ".html") pub-dir))
         (output (org-html-publish-to-html plist filename pub-dir)))
    (unless (equal (expand-file-name output) clean)
      (rename-file output clean t))
    clean))

(setq org-publish-project-alist
      (list
       (list "posts"
             :base-directory (expand-file-name "posts" alvar/org-dir)
             :base-extension "org"
             :publishing-directory (expand-file-name "posts" alvar/public-dir)
             :publishing-function #'alvar/publish-to-html
             :html-head alvar/html-head
             :with-toc nil :with-author nil :with-date t)
       (list "bio"
             :base-directory (expand-file-name "bio" alvar/org-dir)
             :base-extension "org"
             :publishing-directory (expand-file-name "bio" alvar/public-dir)
             :publishing-function #'alvar/publish-to-html
             :html-head alvar/html-head
             :with-toc nil :with-author nil :with-date t)
       (list "podcast"
             :base-directory (expand-file-name "podcast" alvar/org-dir)
             :base-extension "org"
             :publishing-directory (expand-file-name "podcast" alvar/public-dir)
             :publishing-function #'alvar/publish-to-html
             :html-head alvar/html-head
             :with-toc nil :with-author nil :with-date t)
       (list "static"
             :base-directory (expand-file-name "static" alvar/org-dir)
             :base-extension "css\\|jpg\\|jpeg\\|png\\|svg"
             :recursive t
             :publishing-directory alvar/public-dir
             :publishing-function #'org-publish-attachment)
       (list "site" :components '("posts" "bio" "podcast" "static"))))

;;; Metadata collection, shared by both RSS feeds and (later) taxonomy pages

(defun alvar/collect-notes (dir url-path)
  (let (notes)
    (dolist (file (directory-files dir t "\\.org\\'"))
      (let* ((kw (alvar/org-file-keywords file))
             (base (alvar/output-basename file)))
        (push (list :file file
                    :slug base
                    :section url-path
                    :date (alvar/denote-date file)
                    :title (alvar/kw kw "TITLE" base)
                    :description (or (alvar/kw kw "RSS_DESCRIPTION") (alvar/kw kw "DESCRIPTION") "")
                    :image (alvar/kw kw "IMAGE")
                    :tags (alvar/kw-tags kw)
                    :permalink (format "%s/%s/%s.html" alvar/base-url url-path base)
                    :kw kw)
              notes)))
    (sort notes (lambda (a b) (string> (or (plist-get a :date) "") (or (plist-get b :date) ""))))))

(defun alvar/xml-escape (s)
  (replace-regexp-in-string
   "\"" "&quot;"
   (replace-regexp-in-string
    ">" "&gt;"
    (replace-regexp-in-string
     "<" "&lt;"
     (replace-regexp-in-string "&" "&amp;" (or s ""))))))

(defun alvar/rfc822-date (date-str)
  (if date-str
      (format-time-string "%a, %d %b %Y %H:%M:%S %z" (date-to-time date-str))
    ""))

(defun alvar/generate-posts-rss ()
  (let* ((notes (alvar/collect-notes (expand-file-name "posts" alvar/org-dir) "posts"))
         (out (expand-file-name "rss.xml" (expand-file-name "posts" alvar/public-dir))))
    (with-temp-file out
      (insert "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<rss version=\"2.0\"><channel>\n")
      (insert (format "<title>%s</title>\n" (alvar/xml-escape alvar/site-title)))
      (insert (format "<link>%s/posts/</link>\n" alvar/base-url))
      (insert (format "<description>%s</description>\n" (alvar/xml-escape alvar/site-description)))
      (dolist (n notes)
        (insert "<item>\n")
        (insert (format "<title>%s</title>\n" (alvar/xml-escape (plist-get n :title))))
        (insert (format "<link>%s</link>\n" (plist-get n :permalink)))
        (insert (format "<guid isPermaLink=\"true\">%s</guid>\n" (plist-get n :permalink)))
        (insert (format "<pubDate>%s</pubDate>\n" (alvar/rfc822-date (plist-get n :date))))
        (insert (format "<description>%s</description>\n" (alvar/xml-escape (plist-get n :description))))
        (insert "</item>\n"))
      (insert "</channel></rss>\n"))
    (message "RSS posts generado: %s" out)))

(defun alvar/generate-podcast-rss ()
  (let* ((notes (alvar/collect-notes (expand-file-name "podcast" alvar/org-dir) "podcast"))
         (out (expand-file-name "rss.xml" (expand-file-name "podcast" alvar/public-dir))))
    (with-temp-file out
      (insert "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n")
      (insert "<rss version=\"2.0\" xmlns:atom=\"http://www.w3.org/2005/Atom\" ")
      (insert "xmlns:content=\"http://purl.org/rss/1.0/modules/content/\" ")
      (insert "xmlns:itunes=\"http://www.itunes.com/dtds/podcast-1.0.dtd\">\n<channel>\n")
      (insert (format "<title>%s</title>\n" (alvar/xml-escape alvar/podcast-title)))
      (insert (format "<link>%s/podcast/</link>\n" alvar/base-url))
      (insert (format "<description>%s</description>\n" (alvar/xml-escape alvar/podcast-description)))
      (insert (format "<atom:link href=\"%s/podcast/rss.xml\" rel=\"self\" type=\"application/rss+xml\" />\n" alvar/base-url))
      (insert "<itunes:type>episodic</itunes:type>\n")
      (insert (format "<itunes:author>%s</itunes:author>\n" (alvar/xml-escape alvar/podcast-author)))
      (insert (format "<itunes:summary>%s</itunes:summary>\n" (alvar/xml-escape alvar/podcast-description)))
      (insert (format "<itunes:explicit>%s</itunes:explicit>\n" alvar/podcast-explicit))
      (insert (format "<itunes:category text=\"%s\" />\n" alvar/podcast-category))
      (insert (format "<itunes:owner><itunes:name>%s</itunes:name><itunes:email>%s</itunes:email></itunes:owner>\n"
                       (alvar/xml-escape alvar/podcast-author) alvar/podcast-owner-email))
      (when alvar/podcast-image
        (insert (format "<itunes:image href=\"%s\" />\n" alvar/podcast-image)))
      (dolist (n notes)
        (let* ((kw (plist-get n :kw))
               (enclosure-url (or (alvar/kw kw "ENCLOSURE_URL") (alvar/kw kw "AUDIO_URL")))
               (enclosure-type (or (alvar/kw kw "ENCLOSURE_TYPE") "audio/mpeg"))
               (enclosure-length (or (alvar/kw kw "ENCLOSURE_LENGTH") "0"))
               (duration (alvar/kw kw "DURATION")))
          (insert "<item>\n")
          (insert (format "<title>%s</title>\n" (alvar/xml-escape (plist-get n :title))))
          (insert (format "<link>%s</link>\n" (plist-get n :permalink)))
          (insert (format "<guid isPermaLink=\"true\">%s</guid>\n" (plist-get n :permalink)))
          (insert (format "<pubDate>%s</pubDate>\n" (alvar/rfc822-date (plist-get n :date))))
          (insert (format "<description>%s</description>\n" (alvar/xml-escape (plist-get n :description))))
          (insert (format "<itunes:title>%s</itunes:title>\n" (alvar/xml-escape (plist-get n :title))))
          (insert (format "<itunes:author>%s</itunes:author>\n" (alvar/xml-escape alvar/podcast-author)))
          (insert (format "<itunes:summary>%s</itunes:summary>\n" (alvar/xml-escape (plist-get n :description))))
          (when duration
            (insert (format "<itunes:duration>%s</itunes:duration>\n" (alvar/xml-escape duration))))
          (when enclosure-url
            (insert (format "<enclosure url=\"%s\" length=\"%s\" type=\"%s\" />\n"
                             (alvar/xml-escape enclosure-url) enclosure-length enclosure-type)))
          (insert "</item>\n")))
      (insert "</channel></rss>\n"))
    (message "RSS podcast generado: %s" out)))

;;; Home y páginas índice de sección (listan lo que ya recolecta alvar/collect-notes)

(defun alvar/section-index-body (notes)
  (if notes
      (concat "<ul>\n"
              (mapconcat
               (lambda (n)
                 (format "<li><a href=\"%s.html\">%s</a>%s</li>"
                         (plist-get n :slug)
                         (alvar/xml-escape (plist-get n :title))
                         (if (plist-get n :date)
                             (format " <small>(%s)</small>" (plist-get n :date))
                           "")))
               notes "\n")
              "\n</ul>\n")
    "<p>Todavía no hay notas acá.</p>\n"))

(defun alvar/generate-section-index (dir url-path title)
  (let* ((notes (alvar/collect-notes dir url-path))
         (out (expand-file-name "index.html" (expand-file-name url-path alvar/public-dir))))
    (with-temp-file out
      (insert (alvar/html-page "../" title (alvar/section-index-body notes))))
    (message "Índice generado: %s" out)))

(defun alvar/render-org-fragment (file)
  "Export FILE's body (no front matter, no title/toc) as an HTML fragment."
  (with-temp-buffer
    (insert-file-contents file)
    (org-mode)
    (org-export-as 'html nil nil t '(:with-title nil :with-toc nil))))

(defun alvar/recent-item-html (n)
  (let* ((href (format "%s/%s.html" (plist-get n :section) (plist-get n :slug)))
         (title (alvar/xml-escape (plist-get n :title)))
         (image (plist-get n :image))
         (description (plist-get n :description)))
    (concat "<li class=\"recent-item\">\n"
            "<div class=\"recent-item-head\">\n"
            (if image (format "<a href=\"%s\"><img src=\"%s\" alt=\"%s\" width=\"120\"></a>\n" href image title) "")
            "<div class=\"recent-item-text\">\n"
            (format "<h3><a href=\"%s\">%s</a></h3>\n" href title)
            (if (> (length description) 0) (format "<p>%s</p>\n" (alvar/xml-escape description)) "")
            "</div>\n"
            "</div>\n"
            "</li>\n")))

(defun alvar/recent-list-html (notes)
  (if notes
      (concat "<ul class=\"recent-list\">\n" (mapconcat #'alvar/recent-item-html notes "") "</ul>\n")
    "<p>Todavía no hay publicaciones.</p>\n"))

(defun alvar/generate-home ()
  (let* ((posts (alvar/collect-notes (expand-file-name "posts" alvar/org-dir) "posts"))
         (podcast (alvar/collect-notes (expand-file-name "podcast" alvar/org-dir) "podcast"))
         (recent (seq-take
                  (sort (append posts podcast)
                        (lambda (a b) (string> (or (plist-get a :date) "") (or (plist-get b :date) ""))))
                  10))
         (intro-file (expand-file-name "index.org" alvar/org-dir))
         (intro (if (file-exists-p intro-file) (alvar/render-org-fragment intro-file) ""))
         (body (concat intro
                        "<h2>Últimas publicaciones</h2>\n"
                        (alvar/recent-list-html recent)))
         (out (expand-file-name "index.html" alvar/public-dir)))
    (with-temp-file out
      (insert (alvar/html-page "" alvar/site-title body)))
    (message "Home generado: %s" out)))

;;; Entry point

(defun alvar/build ()
  (dolist (sub '("posts" "bio" "podcast"))
    (make-directory (expand-file-name sub alvar/public-dir) t))
  (org-publish "site" t)
  (alvar/generate-posts-rss)
  (alvar/generate-podcast-rss)
  (alvar/generate-home)
  (alvar/generate-section-index (expand-file-name "posts" alvar/org-dir) "posts" "Posts")
  (alvar/generate-section-index (expand-file-name "bio" alvar/org-dir) "bio" "Bio")
  (alvar/generate-section-index (expand-file-name "podcast" alvar/org-dir) "podcast" alvar/podcast-title)
  (message "Build completo en %s" alvar/public-dir))

(when noninteractive
  (alvar/build))

(provide 'publish)
;;; publish.el ends here
