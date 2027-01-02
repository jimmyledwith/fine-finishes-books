/**
 * The lines of an entry form as a sheet: blank striped rows under the lines,
 * down to the foot of the window, as an invoice has in QuickBooks.
 *
 * The blank rows are drawn in a <tbody> of their own and are not lines:
 * nothing on the form reads, totals or saves them. A click on one starts the
 * next line, with the caret in the column clicked; Tab out of the last
 * line's last box does the same. A line started that way and left untouched
 * goes away again when the caret leaves it, so no empty line is saved.
 *
 * LineOrder.attach calls LineSheet.attach for every grid in a dialog.
 */
const LineSheet = {
    MIN: 10,
    MAX: 80,
    _opts: new WeakMap(),

    attach(tbody, opts = {}) {
        if (!tbody || !tbody.closest || !opts.add || LineSheet._opts.has(tbody)) return;
        const table = tbody.closest('#modal table');
        if (!table) return;
        LineSheet._opts.set(tbody, opts);
        table.classList.add('line-sheet');
        const blank = document.createElement('tbody');
        blank.className = 'line-sheet-blank';
        blank.setAttribute('aria-hidden', 'true');  // + Add Line is the same for a screen reader
        tbody.after(blank);
        // pressed, not clicked: the caret leaving another started line must
        // not move the rows under the pointer first
        blank.addEventListener('mousedown', (e) => {
            const cell = e.target.closest('td');
            if (!cell || e.button !== 0) return;
            e.preventDefault();
            LineSheet.start(tbody, cell.cellIndex);
        });
        tbody.addEventListener('keydown', (e) => LineSheet._tab(tbody, e));
        tbody.addEventListener('focusout', (e) => LineSheet._left(tbody, e));
        new MutationObserver(() => LineSheet.fill(tbody)).observe(tbody, { childList: true });
        LineSheet.fill(tbody);
    },

    // The boxes of a line a person can go to, in order; not its buttons
    fields(row) {
        return Array.from(row.querySelectorAll('input, select, textarea'))
            .filter(el => !el.disabled && el.offsetWidth > 0 && el.tabIndex >= 0 && !el.closest('.line-order-cell'));
    },

    // What a line says, to know one that was started and left as it was
    said(row) {
        return JSON.stringify(Array.from(row.querySelectorAll('input, select, textarea'))
            .filter(el => !el.classList.contains('cbx-input'))
            .map(el => (el.type === 'checkbox' ? el.checked : el.value)));
    },

    // No item or account picked, nothing written, no amount
    empty(row) {
        const first = row.querySelector('select');
        if (first && first.value) return false;
        return Array.from(row.querySelectorAll('input, textarea')).every(el => {
            if (el.type === 'checkbox' || el.type === 'hidden' || el.classList.contains('cbx-input')) return true;
            if (el.type === 'number') return !Number(el.value) || (Number(el.value) === 1 && /qty|quantity/.test(el.className + el.name));
            return !el.value.trim();
        });
    },

    // The next line: the last one if it has nothing on it yet, else a new one
    start(tbody, column = 0) {
        if (typeof App !== 'undefined' && App && typeof App.isLocked === 'function' && App.isLocked()) return;
        let row = LineOrder.rows(tbody).pop();
        if (!row || !LineSheet.empty(row)) {
            LineSheet._opts.get(tbody).add();
            row = LineOrder.rows(tbody).pop();
            row.dataset.sheetStarted = LineSheet.said(row);
        }
        const go = () => {
            const fields = LineSheet.fields(row);
            const cell = row.cells[column];
            const field = fields.find(el => cell && cell.contains(el)) || fields[0];
            if (!field) return false;
            if (field.tagName === 'SELECT' && !field.hasAttribute('data-no-search') && !go.late) return false;
            field.focus();
            if (field.select && field.type !== 'checkbox') field.select();
            return true;
        };
        // At once, so the first key typed is not lost; but a new line's
        // pickers get their type-ahead boxes only once this task is done
        if (!go()) setTimeout(() => { go.late = true; go(); }, 0);
    },

    _tab(tbody, e) {
        if (e.key !== 'Tab' || e.shiftKey || e.altKey || e.ctrlKey || e.metaKey || e.defaultPrevented) return;
        const row = LineOrder.rows(tbody).pop();
        if (!row || !row.contains(e.target) || LineSheet.empty(row)) return;
        if (LineSheet.fields(row).pop() !== e.target) return;
        e.preventDefault();
        LineSheet.start(tbody);
    },

    _left(tbody, e) {
        const row = e.target.closest('tr');
        if (!row || row.dataset.sheetStarted === undefined) return;
        setTimeout(() => {
            // not under a mouse press: the button pressed must not move
            if (typeof LineDesc !== 'undefined' && LineDesc._pressing) { setTimeout(() => LineSheet._left(tbody, { target: row }), 50); return; }
            if (!document.hasFocus() || !row.isConnected || row.contains(document.activeElement)) return;
            LineSheet._drop(tbody, row);
        }, 0);
    },

    // A started line with nothing put on it, taken away
    _drop(tbody, row) {
        if (LineSheet.said(row) !== row.dataset.sheetStarted || LineOrder.rows(tbody).length < 2) return;
        LineOrder.removeRow(row);
        const { changed } = LineSheet._opts.get(tbody);
        if (changed) changed();
    },

    // Blank rows to the foot of the window, ten at least, lines included
    fill(tbody) {
        const blank = tbody.nextElementSibling;
        if (!blank || !blank.classList.contains('line-sheet-blank')) return;
        const rows = LineOrder.rows(tbody);
        const like = rows[rows.length - 1];
        // a column the form hides (an invoice's cost code, with no job) is
        // hidden here by the same class
        const cells = Array.from((like || tbody.closest('table').tHead.rows[0]).cells)
            .map(c => (c.classList.contains('sales-cost-col') ? `<td class="sales-cost-col"${c.hidden ? ' hidden' : ''}></td>` : '<td></td>')).join('');
        const height = (rows[0] && rows[0].offsetHeight) || 27;
        const draw = (n) => {
            const at = tbody.rows.length;
            blank.innerHTML = Array.from({ length: n }, (_, i) =>
                `<tr style="height:${height}px"${(at + i) % 2 ? ' class="line-sheet-odd"' : ''}>${cells}</tr>`).join('');
        };
        const least = Math.max(1, LineSheet.MIN - rows.length);
        draw(least);
        // the form's buttons are at the window's foot: the room above them
        const foot = tbody.closest('form')?.querySelector(':scope > .form-actions');
        const above = foot && foot.previousElementSibling;
        if (!above) return;
        const free = foot.getBoundingClientRect().top - above.getBoundingClientRect().bottom;
        const scale = foot.offsetWidth ? foot.getBoundingClientRect().width / foot.offsetWidth : 1;
        const more = Math.floor((free / (scale || 1) - 24) / height);
        if (more > 0) draw(Math.min(least + more, LineSheet.MAX));
    },
};

// Enter in a started line sends the form with the caret still in it
document.addEventListener('submit', (e) => {
    if (!e.target || !e.target.querySelectorAll) return;
    e.target.querySelectorAll('tr[data-sheet-started]').forEach(row => LineSheet._drop(row.parentNode, row));
}, true);

if (typeof window !== 'undefined' && window.addEventListener) {
    window.addEventListener('resize', () => {
        const blank = document.querySelector('#modal .line-sheet-blank');
        if (blank) LineSheet.fill(blank.previousElementSibling);
    });
}
