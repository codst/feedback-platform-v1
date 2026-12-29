function getCsrfToken() {
    const tokenInput = document.querySelector('[name=csrfmiddlewaretoken]');
    if (tokenInput && tokenInput.value) return tokenInput.value;
    const match = document.cookie.match(/csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : '';
}

function escapeHtml(text) {
    if (!text) return '';
    return String(text)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#039;');
}

// ---------------------------------------------------------------------------
// Dynamic PostQuestion formset rows (create / edit)
// ---------------------------------------------------------------------------

function initQuestionBuilder() {
    const addBtn = document.getElementById('add-question-btn');
    const rows = document.getElementById('question-rows');
    const template = document.getElementById('empty-question-template');
    const totalFormsInput = document.getElementById('id_questions-TOTAL_FORMS');
    if (!addBtn || !rows || !template || !totalFormsInput) return;

    addBtn.addEventListener('click', () => {
        const index = parseInt(totalFormsInput.value, 10) || 0;
        const html = template.innerHTML.replace(/__prefix__/g, String(index));
        rows.insertAdjacentHTML('beforeend', html);
        totalFormsInput.value = String(index + 1);
        const input = rows.lastElementChild?.querySelector('input[type="text"]');
        if (input) input.focus();
    });

    rows.addEventListener('click', (e) => {
        const removeBtn = e.target.closest('.remove-question-btn');
        if (removeBtn) {
            removeBtn.closest('.question-row')?.remove();
        }
    });
}

// ---------------------------------------------------------------------------
// Opt-in sandboxed iframe loader for unknown external hosts
// ---------------------------------------------------------------------------

function handleLoadEmbed(btn) {
    const url = btn.dataset.embedUrl;
    const slot = document.getElementById('opt-in-embed-slot');
    if (!url || !slot) return;

    if (!slot.hidden) {
        slot.hidden = true;
        slot.innerHTML = '';
        btn.textContent = 'Try live embed';
        return;
    }

    const iframe = document.createElement('iframe');
    iframe.src = url;
    iframe.title = 'External project preview';
    iframe.loading = 'lazy';
    iframe.referrerPolicy = 'no-referrer';
    // Omit allow-same-origin so untrusted pages cannot escape the sandbox
    iframe.setAttribute('sandbox', 'allow-scripts allow-popups allow-popups-to-escape-sandbox');
    slot.innerHTML = '';
    slot.appendChild(iframe);
    slot.hidden = false;
    btn.textContent = 'Hide embed';
}

// ---------------------------------------------------------------------------
// Polymorphic 5-star ratings
// ---------------------------------------------------------------------------

function renderWidgetState(widget, avgRating, ratingCount, userRating) {
    widget.querySelectorAll('.star-btn').forEach((btn) => {
        const val = parseInt(btn.value, 10);
        const active = userRating && val <= userRating;
        btn.classList.toggle('is-selected', Boolean(active));
        btn.innerHTML = active ? '&#9733;' : '&#9734;';
    });
    const summary = widget.querySelector('.rating-summary');
    if (summary) {
        summary.textContent = ratingCount > 0
            ? `${Number(avgRating).toFixed(1)}/5 (${ratingCount})`
            : 'unrated (0)';
    }
}

async function handleRatingSubmit(form, submitter) {
    const widget = form.closest('.rating-widget');
    const score = submitter ? parseInt(submitter.value, 10) : 0;
    if (!widget || score < 1 || score > 5) return;

    const buttons = widget.querySelectorAll('.star-btn');
    buttons.forEach((b) => { b.disabled = true; });

    try {
        const response = await fetch(widget.dataset.rateUrl, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCsrfToken(),
                'X-Requested-With': 'XMLHttpRequest',
                'Accept': 'application/json',
            },
            body: JSON.stringify({ score }),
        });

        if (response.status === 401) {
            window.location.href = `/login/?next=${encodeURIComponent(window.location.pathname)}`;
            return;
        }
        const data = await response.json().catch(() => ({}));
        if (!response.ok || !data.success) return;

        document
            .querySelectorAll(`.rating-widget[data-target-type="${data.target_type}"][data-object-id="${data.object_id}"]`)
            .forEach((w) => renderWidgetState(w, data.avg_rating, data.rating_count, data.user_rating));
    } catch (err) {
        console.error('Rating request failed:', err);
    } finally {
        buttons.forEach((b) => { b.disabled = false; });
    }
}

// ---------------------------------------------------------------------------
// Sharing
// ---------------------------------------------------------------------------

async function handleShare(btn) {
    const url = btn.dataset.shareUrl || window.location.href;
    const title = btn.dataset.shareTitle || document.title;
    const toast = btn.parentElement?.querySelector('.share-toast');

    if (navigator.share) {
        try {
            await navigator.share({ title, url });
            return;
        } catch (err) {
            if (err.name === 'AbortError') return;
        }
    }

    try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
            await navigator.clipboard.writeText(url);
        } else {
            const tempInput = document.createElement('input');
            tempInput.value = url;
            document.body.appendChild(tempInput);
            tempInput.select();
            document.execCommand('copy');
            document.body.removeChild(tempInput);
        }
        if (toast) {
            toast.style.display = 'inline-block';
            setTimeout(() => { toast.style.display = 'none'; }, 2000);
        }
    } catch {
        prompt('Copy post URL:', url);
    }
}

// Delegated events
document.addEventListener('submit', (e) => {
    const ratingForm = e.target.closest('.rating-form');
    if (ratingForm) {
        e.preventDefault();
        handleRatingSubmit(ratingForm, e.submitter);
    }
});

document.addEventListener('click', (e) => {
    const shareBtn = e.target.closest('.share-btn');
    if (shareBtn) {
        e.preventDefault();
        handleShare(shareBtn);
        return;
    }
    const embedBtn = e.target.closest('.load-embed-btn');
    if (embedBtn) {
        e.preventDefault();
        handleLoadEmbed(embedBtn);
    }
});

document.addEventListener('DOMContentLoaded', initQuestionBuilder);
