/* Upload reference images for reference-guided poster generation. */
(function () {
    'use strict';
    window.FaceReferenceUploads = class {
        constructor(entries, notify) {
            this.entries = entries;
            this.notify = notify;
            this.input = document.getElementById('referenceImage');
            this.preview = document.getElementById('uploadPreview');
            this.input.addEventListener('change', () => this.addFiles());
            window.addEventListener('beforeunload', () => this.entries.forEach(entry => URL.revokeObjectURL(entry.url)));
        }
        render() {
            this.preview.replaceChildren();
            this.preview.hidden = this.entries.length === 0;
            this.preview.style.display = this.entries.length ? 'flex' : 'none';
            this.entries.forEach((entry, index) => {
                const card = document.createElement('div');
                card.style.cssText = 'width:120px;padding:8px;border:1px solid var(--border);border-radius:10px;';
                const image = document.createElement('img');
                image.src = entry.url;
                image.alt = 'Reference image ' + (index + 1);
                image.style.cssText = 'width:100%;height:90px;object-fit:contain;border-radius:6px;';
                const name = document.createElement('div');
                name.textContent = (index + 1) + '. ' + entry.file.name;
                name.style.cssText = 'font-size:12px;overflow-wrap:anywhere;margin:6px 0;';
                const remove = document.createElement('button');
                remove.type = 'button';
                remove.className = 'btn btn-secondary btn-sm';
                remove.textContent = 'Remove';
                remove.setAttribute('aria-label', 'Remove ' + entry.file.name);
                remove.addEventListener('click', () => {
                    URL.revokeObjectURL(entry.url);
                    this.entries.splice(index, 1);
                    this.render();
                });
                card.append(image, name, remove);
                this.preview.append(card);
            });
        }
        addFiles() {
            const files = Array.from(this.input.files);
            this.input.value = '';
            if (this.entries.length + files.length > 8) return this.notify('Attach up to 8 reference images.');
            let total = this.entries.reduce((sum, entry) => sum + entry.file.size, 0);
            for (const file of files) {
                if (!['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 10 * 1024 * 1024) {
                    return this.notify('Choose JPG, PNG or WebP images up to 10 MB each.');
                }
                total += file.size;
            }
            if (total > 30 * 1024 * 1024) return this.notify('Attachments must total 30 MB or less.');
            files.forEach(file => this.entries.push({ file, url: URL.createObjectURL(file) }));
            this.render();
        }
    };
}());
