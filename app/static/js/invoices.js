/**
 * The "Create Invoices" form — QB2003's crown jewel, yellow paper
 * texture and all. We use an HTML table instead of a custom grid;
 * auto-fill on item selection lives in itemSelected() below.
 */

/**
 * Line arithmetic shared by every sales form — invoice, sales receipt,
 * estimate, credit memo and recurring schedule. A line rounds to the cent
 * the way the server stores it (accounting._q, half up), tax is taken on
 * the rounded taxable lines, and the total is their sum, so the figure a
 * form shows is the figure that posts. The credit memo and recurring forms
 * had no arithmetic at all: picking an item filled no price, nothing showed
 * a total, and $0.00 documents were saved (2.17.3 exploratory, W-M1 / F14).
 */
const SalesLines = {
    // To the cent, half away from zero, as the server's _q rounds: -2.005
    // is -2.01, never -2.00. The size is rounded and the sign put back, so a
    // negative half goes away from zero (Math.round(-200.5) is -200). The
    // value is read to 15 significant digits, all a double holds, and the
    // point is moved in that decimal text rather than by multiplying: 1.005
    // * 100 is 100.49999... in floating point, and 0.3 * 2.15 is
    // 0.6449999999999999, which is 0.645 to 15 digits and so $0.65 (#783).
    cents(x) {
        const n = Number(x) || 0;
        if (!Number.isFinite(n)) return n;
        const [digits, exp] = Math.abs(n).toPrecision(15).split('e');
        const r = Math.round(Number(`${digits}e${Number(exp || 0) + 2}`));
        const back = Number(`${r}e-2`); // NaN past 1e21, where r's text has an exponent
        return (n < 0 && r ? -1 : 1) * (Number.isFinite(back) ? back : r / 100);
    },

    // Fill a line from the item picked in its .line-item select: description,
    // price and the item's tax flag. Returns the item, or null for "--".
    // `allowNegative: false` is for a form whose server takes no discount
    // line (estimate, credit memo, recurring schedule): a Discount item's
    // price box keeps its floor there, so the form never offers a negative
    // price the save then refuses.
    fillFromItem(row, items, { allowNegative = true } = {}) {
        const itemId = row.querySelector('.line-item')?.value;
        const item = (items || []).find(i => i.id == itemId);
        if (!item) return null;
        const desc = row.querySelector('.line-desc');
        if (desc) desc.value = item.description || item.name;
        const rate = row.querySelector('.line-rate');
        if (rate) {
            rate.value = item.rate;
            // A Discount item's price is entered negative (-10.00); any other
            // item gets back the floor its box had.
            if (item.is_discount && allowNegative && rate.dataset) {
                if (rate.dataset.floor === undefined) rate.dataset.floor = rate.getAttribute('min') || '';
                rate.removeAttribute('min');
                rate.placeholder = '-10.00';
            } else if (rate.dataset && rate.dataset.floor !== undefined) {
                if (rate.dataset.floor) rate.setAttribute('min', rate.dataset.floor);
                delete rate.dataset.floor;
                rate.placeholder = '';
            }
        }
        const tax = row.querySelector('.line-taxable');
        if (tax) {
            // An exempt customer's boxes are held off (TaxExempt); remember
            // the item's flag for when the form switches back.
            if (tax.disabled) tax.dataset.was = item.is_taxable !== false ? '1' : '0';
            else tax.checked = item.is_taxable !== false;
        }
        return item;
    },

    // The stock a tracked item has, as a small note under the line's
    // quantity box (#642): "2 on hand", in the warning colour once it is
    // below zero. Nothing for a service or an untracked item. Drawn from
    // the items the form already fetched, so it costs no request.
    onHandHtml(itemId, items) {
        const item = (items || []).find(i => i.id == itemId);
        const tracked = !!(item && item.track_inventory);
        const count = tracked ? Number(item.quantity_on_hand || 0) : 0;
        const colour = count < 0 ? 'var(--text-warning)' : 'var(--text-muted)';
        return `<div class="line-on-hand" style="font-size:10px; white-space:nowrap; color:${colour};"${tracked ? '' : ' hidden'}>${tracked ? `${count.toLocaleString()} on hand` : ''}</div>`;
    },

    // Redraw the row's on-hand note for the item now picked.
    showOnHand(row, items) {
        const note = row.querySelector('.line-on-hand');
        if (!note) return;
        note.outerHTML = SalesLines.onHandHtml(row.querySelector('.line-item')?.value, items);
    },

    // Recompute every row of `tbody` and return {subtotal, tax, total}. A
    // row without a Tax box counts as taxable, as it does on the server.
    totals(tbody, taxPct, currency) {
        let subtotal = 0, taxable = 0;
        (tbody ? [...tbody.querySelectorAll('tr')] : []).forEach(row => {
            const qty = parseFloat(row.querySelector('.line-qty')?.value) || 0;
            const rate = parseFloat(row.querySelector('.line-rate')?.value) || 0;
            const amount = SalesLines.cents(qty * rate);
            subtotal += amount;
            if (row.querySelector('.line-taxable')?.checked !== false) taxable += amount;
            const cell = row.querySelector('.line-amount');
            if (cell) cell.textContent = SalesLines.money(amount, currency);
        });
        subtotal = SalesLines.cents(subtotal);
        const tax = SalesLines.tax(SalesLines.cents(taxable), taxPct);
        return { subtotal, tax, total: SalesLines.cents(subtotal + tax) };
    },

    // Tax on an amount at a percent typed on a form, to the cent, half up:
    // the figure the server stores. It is worked in whole cents and
    // ten-thousandths of a percent (a rate keeps four places), because a
    // binary fraction can put a half cent on the wrong side: $175,800.00
    // at 1.0875% is $1,911.825, so $1,911.83, and floating point showed
    // $1,911.82; a purchase order showed $8.41 for 8.25% of $102.00.
    tax(amount, taxPct) {
        const cents = Math.round((Number(amount) || 0) * 100);
        const units = SalesLines.percentUnits(taxPct);
        const product = Math.abs(cents * units) + 500000;
        if (!Number.isSafeInteger(product)) {
            return SalesLines.cents(SalesLines.cents(amount) * (parseFloat(taxPct) || 0) / 100);
        }
        const whole = (product - product % 1000000) / 1000000;
        return ((cents < 0) !== (units < 0) && whole ? -whole : whole) / 100;
    },

    // A typed percent in ten-thousandths ("8.875" is 88750), read from its
    // digits rather than through a binary fraction. A fifth place rounds
    // half up, as the server rounds the rate it is sent.
    percentUnits(taxPct) {
        const text = String(taxPct ?? '').trim();
        const m = /^(\d*)(?:\.(\d*))?$/.exec(text);
        if (!m || !(m[1] || m[2])) return Math.round((parseFloat(text) || 0) * 10000);
        const places = ((m[2] || '') + '00000').slice(0, 5);
        return Number(m[1] || 0) * 10000 + Number(places.slice(0, 4)) + (places[4] >= '5' ? 1 : 0);
    },

    // Write totals into the form's Subtotal / Tax / Total cells (by id).
    show(t, ids, currency) {
        const put = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = SalesLines.money(v, currency); };
        put(ids[0], t.subtotal); put(ids[1], t.tax); put(ids[2], t.total);
    },

    // Money as the document prints it: dollars in the home currency; a
    // foreign document carries its ISO code ("EUR 850.00"), so a euro
    // invoice never reads as $850.00 (W-M2). Matches the PDF's filter.
    money(amount, currency, places = 2) {
        const home = ((typeof App !== 'undefined' && App.settings && App.settings.home_currency) || 'USD').toUpperCase();
        const code = String(currency || '').trim().toUpperCase();
        const n = Number(amount) || 0;
        if (!code || code === home) {
            if (places === 2) return formatCurrency(amount);
            return new Intl.NumberFormat('en-US', { style: 'currency', currency: home, minimumFractionDigits: 2, maximumFractionDigits: places }).format(n);
        }
        const digits = n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: places });
        return `${code} ${digits}`;
    },

    // A unit price: two places, or up to four when it has them ($0.045).
    rate(value, currency) { return SalesLines.money(value, currency, 4); },

    // A document's tax rate (a fraction) as the percent it prints: at least
    // two places, up to the four a rate keeps ("8.875", "8.25", "7.00"), as
    // the PDFs print it (pdf_service's tax_percent filter).
    taxPercent(fraction) {
        return ((parseFloat(fraction) || 0) * 100).toFixed(4).replace(/0{1,2}$/, '');
    },

    // Send a sales document. One that adds up to $0.00 comes back refused
    // (409, code "zero_total") unless the person says it is meant to be:
    // no-charge warranty work is a real invoice, a form that filled in no
    // price was the accident (2.17.3 exploratory, W-M1 / F14). Ask the
    // server's question ("This invoice adds up to $0.00. Save it anyway?")
    // and on yes send it once more with allow_zero_total. `send(allow)`
    // makes the request; resolves to its answer, or null for no.
    // A refused save that needs only the user's say-so is asked and sent
    // again with the flag the server named: a $0.00 document (409
    // "zero_total") and, since 2.22.2, a customer past their credit limit
    // (409 "credit_limit", #256). `send(flags)` makes the request; flags is
    // {} first, then what the server asked for, so both can be granted in
    // one save. Returns null when the user said no.
    async sendAllowingZero(send, flags = {}) {
        try {
            return await send(flags);
        } catch (err) {
            const code = err && err.status === 409 && err.detail && err.detail.code;
            const flag = code === 'zero_total' ? 'allow_zero_total'
                : code === 'credit_limit' ? 'allow_over_credit_limit' : null;
            if (!flag || flags[flag]) throw err;
            if (!confirm(err.detail.question || err.message)) return null;
            return SalesLines.sendAllowingZero(send, { ...flags, [flag]: true });
        }
    },
};
window.SalesLines = SalesLines;

// Whether a new sales line's Tax box starts ticked and a new item is taxable:
// the company's "New lines and items are taxable" setting (#486), on unless
// it is "false". A stored line or an item that says is_taxable keeps it.
// Here beside SalesLines, which every sales form already loads.
const TaxDefault = {
    on() {
        const s = (typeof App !== 'undefined' && App && App.settings) || {};
        return s.new_lines_taxable !== 'false';
    },
    // The Tax box's attribute for a line drawn from `line` (blank = new).
    checked(line) {
        const flag = line ? line.is_taxable : undefined;
        return (flag === true || (flag !== false && TaxDefault.on())) ? 'checked' : '';
    },
};
window.TaxDefault = TaxDefault;

const InvoicesPage = {
    // The document's literal face, as the PDF prints it: a flagged pledge is a
    // PLEDGE, a sales receipt a SALES RECEIPT (a nonprofit's a DONATION
    // RECEIPT), everything else an INVOICE regardless of company vocabulary.
    docLabel(inv) {
        if (inv.is_sales_receipt) return Terms.isNonprofit() ? 'Donation Receipt' : 'Sales Receipt'; // literal face
        return inv.is_pledge ? 'Pledge' : 'Invoice'; // literal face
    },

    // The form's title, Save button and saved toast. A nonprofit's follow
    // the pledge box (a program fee is an Invoice, a pledge a Pledge); every
    // other company keeps the dictionary's words.
    formTitle(id, pledge) {
        if (!Terms.isNonprofit()) return Terms.text(id ? 'Edit Invoice' : 'New Invoice');
        return `${id ? 'Edit' : 'New'} ${InvoicesPage.docLabel({ is_pledge: pledge })}`; // literal face
    },
    // Whether a nonprofit's form starts with "This is a pledge" ticked: an
    // edit shows the saved flag; a new document is a pledge, except one
    // opened from a grant's Bill grant costs, which asks the donor to repay
    // costs and so is an invoice.
    pledgeStarts(id, inv, opts) {
        if (id) return !!(inv && inv.is_pledge);
        return !(opts && opts.openJobCosts);
    },
    saveNoun(pledge) {
        return Terms.isNonprofit() ? InvoicesPage.docLabel({ is_pledge: pledge }) : T('Invoice');
    },
    saveLabel(id, pledge) {
        return `Save ${InvoicesPage.saveNoun(pledge)}`;
    },
    // The document's word inside the form's sentences (the create note,
    // Save & New, the $0.00 and credit-limit questions), lower case: a
    // nonprofit's follows the pledge box, every other company keeps the
    // dictionary's word.
    noun(pledge) {
        return Terms.isNonprofit() ? InvoicesPage.docLabel({ is_pledge: pledge }).toLowerCase() : T('invoice');
    },
    // Whether the form's pledge box is ticked (a nonprofit's form only)
    formPledge(form) {
        return !!(form && form.is_pledge && form.is_pledge.checked);
    },
    // The view window's word for the document: a nonprofit's names its
    // printed face (a milestone or program-fee invoice is an Invoice);
    // every other company keeps the dictionary's word.
    viewNoun(inv) {
        return Terms.isNonprofit() ? InvoicesPage.docLabel(inv) : T('Invoice');
    },
    // The same word inside a sentence ("on this pledge"), lower case
    viewWord(inv) {
        return Terms.isNonprofit() ? InvoicesPage.docLabel(inv).toLowerCase() : T('invoice');
    },
    // Why a row's Mark Sent or Write Off is unavailable ('' when it is
    // not): the row keeps the button, grayed, with this as its reason (#1647)
    markSentOff(inv) {
        if (inv.status === 'draft') return '';
        const w = InvoicesPage.viewWord(inv);
        return inv.status === 'void' ? `A void ${w} cannot be marked sent` : `This ${w} is already sent`;
    },
    writeOffOff(inv) {
        const w = InvoicesPage.viewWord(inv);
        if (inv.status === 'void') return `A void ${w} has nothing to write off`;
        return parseFloat(inv.balance_due) > 0 ? '' : `Nothing is open on this ${w}`;
    },
    // viewNoun as an onclick argument, so a dialog or toast opened from the
    // window names the same document the window does
    nounArg(inv) {
        return escapeHtml(JSON.stringify(InvoicesPage.viewNoun(inv)));
    },
    savedToast(updated, form) {
        if (!Terms.isNonprofit()) return Terms.text(updated ? 'Invoice updated' : 'Invoice created');
        const pledge = !!(form && form.is_pledge && form.is_pledge.checked);
        return `${InvoicesPage.docLabel({ is_pledge: pledge })} ${updated ? 'updated' : 'created'}`; // literal face
    },
    pledgeToggled(pledge, id) {
        const title = $('#modal-title');
        if (title) title.textContent = InvoicesPage.formTitle(id, pledge);
        const btn = $('#invoice-form .form-actions button[type="submit"]:not([data-save-new])');
        if (btn) btn.textContent = InvoicesPage.saveLabel(id, pledge);
        const noun = InvoicesPage.noun(pledge);
        const said = $('#inv-create-note [data-doc-noun]');
        if (said) said.textContent = noun;
        const andNew = $('#invoice-form [data-save-new]');
        if (andNew) andNew.title = `Save this ${noun} and start the next one`;
    },

    async render() {
        // Sales receipts are invoices under the hood; they get their own
        // page, so keep them out of this list. The first page at once and
        // the rest in the background (#1647; issue #191 is why every row).
        const source = await listSource('/invoices?is_sales_receipt=false');
        const invoices = source.rows;
        return renderListPage({
            title: T('Invoices'),
            headerHtml: `<button class="btn btn-primary" ${App.shortcutAttrs('N', T('New Invoice'))} onclick="InvoicesPage.showForm()">+ ${T('New Invoice')}</button>`
                + (invoices.length ? ` <button class="btn btn-secondary" data-invoice-print-all onclick="InvoicesPage.printAll()" title="Print every ${T('invoice')} the list holds, as filtered and sorted, each on its own page">Print all</button>` : ''),
            filter: {
                id: 'inv-status-filter',
                options: [['draft', 'Draft'], ['sent', 'Sent'], ['partial', 'Partial'], ['paid', 'Paid'], ['void', 'Void']],
            },
            empty: Terms.text(`<p>No invoices yet.</p>
                <button class="btn btn-primary" onclick="InvoicesPage.showForm()" style="margin-top:10px;">+ Create your first invoice</button>`),
            // Every column but Actions sorts (#650); until a heading is
            // pressed the list keeps the server's order, newest first.
            columns: [
                { label: '#', key: 'invoice_number' },
                { label: T('Customer'), key: 'customer_name' },
                { label: 'Date', key: 'date' },
                { label: 'Due Date', key: 'due_date' },
                { label: 'Status', key: 'status' },
                { label: 'Total', cls: 'amount', key: 'total' },
                { label: 'Balance', cls: 'amount', key: 'balance_due' },
                'Actions',
            ],
            sort: { id: 'inv-list' },
            items: invoices,
            source,
            row: inv => `<tr class="inv-row" data-status="${inv.status}" data-id="${inv.id}">
                    <td><strong>${escapeHtml(inv.invoice_number)}</strong></td>
                    <td>${escapeHtml(inv.customer_name || '')}</td>
                    <td>${formatDate(inv.date)}</td>
                    <td>${formatDate(inv.due_date)}</td>
                    <td>${statusBadge(inv.status)}</td>
                    <td class="amount">${SalesLines.money(inv.total, inv.currency)}</td>
                    <td class="amount">${SalesLines.money(inv.balance_due, inv.currency)}</td>
                    <td class="actions">
                        <button class="btn btn-sm btn-secondary" onclick="InvoicesPage.view(${inv.id})">View</button>
                        <button class="btn btn-sm btn-secondary" onclick="window.open('/api/invoices/${inv.id}/print-preview','_blank')">Print</button>
                        <button class="btn btn-sm btn-secondary" onclick="InvoicesPage.showForm(${inv.id})">Edit</button>
                        ${rowAction('Mark Sent', `InvoicesPage.markSent(${inv.id}, ${InvoicesPage.nounArg(inv)})`, { cls: 'btn-primary', off: InvoicesPage.markSentOff(inv) })}
                        ${rowAction('Write Off', `InvoicesPage.showWriteOff(${inv.id}, ${parseFloat(inv.balance_due) || 0}, ${InvoicesPage.nounArg(inv)})`, { off: InvoicesPage.writeOffOff(inv) })}
                    </td>
                </tr>`,
        });
    },

    // Print all (#1007): every invoice the list holds, as filtered and in
    // the order it is sorted, across all its pages (#1647), in one print
    // preview, each on a page of its own. The same window.open as one
    // invoice's Print, so the desktop app opens its print window (#823).
    // Printing marks nothing as sent. A print preview draws up to
    // PRINT_ALL_MAX (the server's print_all.MAX_INVOICES: a Mac prints the
    // run's PDF, about 19 seconds for 200 and a minute and a half for
    // 1,000); a longer list is offered in consecutive parts.
    async printAll() {
        const ids = (await ListView.whole('inv-list')).map(inv => inv.id).filter(Boolean);
        if (!ids.length) {
            toast(`No ${T('invoices')} in the list to print.`, 'error');
            return;
        }
        const max = InvoicesPage.PRINT_ALL_MAX;
        if (ids.length <= max) {
            InvoicesPage.printPart(ids);
            return;
        }
        InvoicesPage._printIds = ids;
        const n = v => Number(v).toLocaleString('en-US');
        const parts = [];
        for (let from = 0; from < ids.length; from += max) {
            const to = Math.min(ids.length, from + max);
            parts.push(`<button type="button" class="btn btn-secondary" data-print-part="${from}" onclick="InvoicesPage.printPartAt(this)">${n(from + 1)}–${n(to)}</button>`);
        }
        openModal(`Print all ${T('invoices')}`, `
            <p style="margin:0 0 10px;">The list holds ${n(ids.length)} ${T('invoices')}. They print ${n(max)} at a time:
                print each part in turn, in the list's order.</p>
            <div class="btn-group" style="flex-wrap:wrap;">${parts.join('')}</div>
            <div class="form-actions"><button type="button" class="btn btn-secondary" onclick="closeModal()">Close</button></div>`);
    },
    PRINT_ALL_MAX: 200,

    // One part of a long Print all; the button says it was opened.
    printPartAt(button) {
        const from = Number(button.dataset.printPart);
        const ids = (InvoicesPage._printIds || []).slice(from, from + InvoicesPage.PRINT_ALL_MAX);
        if (!ids.length) return;
        InvoicesPage.printPart(ids);
        if (!/opened/.test(button.textContent)) button.textContent = `${button.textContent.trim()} (opened)`;
    },

    printPart(ids) {
        window.open(`/api/invoices/print-preview?ids=${ids.join(',')}`, '_blank');
    },

    // Forgive an open balance (a pledge that will never be paid, a balance
    // too small to collect): a write-off credit memo to Bad Debt Expense,
    // applied at once. Any company, since 2.22.2 (#255); it was drawn for
    // a nonprofit only, though the route never minded.
    showWriteOff(id, balance, noun = T('Invoice')) {
        openModal('Write Off Balance', `
            <form onsubmit="InvoicesPage.saveWriteOff(event, ${id})" data-amount-form>
                <div class="form-grid">
                    <div class="form-group"><label>Date *</label><input name="date" type="date" required value="${todayISO()}"></div>
                    <div class="form-group"><label>Amount *</label><input name="amount" class="money" type="number" step="any" required value="${balance.toFixed(2)}"></div>
                    <div class="form-group full-width"><label>Memo</label><input name="memo" placeholder="${Terms.isNonprofit() ? 'e.g. pledge withdrawn' : 'e.g. too small to collect'}"></div>
                </div>
                <div style="font-size:11px;color:var(--gray-500);margin-top:6px">Posts a credit memo to Bad Debt Expense and applies it to this ${noun.toLowerCase()}. Void the credit memo to undo.</div>
                <div class="form-actions">
                    <button type="button" class="btn btn-secondary" onclick="closeModal()">Cancel</button>
                    <button type="submit" class="btn btn-primary">Write Off</button>
                </div>
            </form>`);
    },

    async saveWriteOff(e, id) {
        e.preventDefault();
        const form = e.target;
        try {
            const cm = await API.post(`/invoices/${id}/write-off`, {
                date: form.date.value, amount: parseFloat(form.amount.value), memo: form.memo.value || null,
            });
            toastPosted(`Written off as credit memo ${cm.memo_number}`);
            closeModal();
            App.navigate('#/invoices');
        } catch (err) { AmountProblem.show(form, err, { amount: ['Write-off'] }); toast(err.message, 'error'); }
    },

    async view(id) {
        const [inv, settings] = await Promise.all([
            API.get(`/invoices/${id}`),
            API.get('/settings'),
        ]);
        const money = (v) => SalesLines.money(v, inv.currency);
        // the item the line holds, as the server names it: an item made
        // inactive since is still named (NEW-318)
        const itemLabel = (l) => {
            if (!l.item_name) return '';
            return l.item_code ? `${l.item_code} — ${l.item_name}` : l.item_name;
        };
        // words with no item and no price: a title over the lines under it
        const titled = (l) => l.description && !l.item_id && l.rate != null && !Number(l.rate) && !Number(l.amount);
        let linesHtml = inv.lines.map(l => titled(l)
            ? `<tr><td></td><td style="font-weight:bold">${escapeHtml(l.description)}</td><td class="amount"></td><td class="amount"></td><td class="amount"></td></tr>`
            : `<tr><td>${escapeHtml(itemLabel(l))}</td><td>${escapeHtml(l.description || '')}</td><td class="amount">${l.quantity}</td>
             <td class="amount">${SalesLines.rate(l.rate, inv.currency)}</td><td class="amount">${money(l.amount)}</td></tr>`
        ).join('');
        // A pay application's invoice with no lines (#751, #815): name what it
        // bills (the release, the retainage a lower percent gives back), and
        // drop the $0.00 subtotal, tax and total rows. The rows are the
        // server's (GET /invoices/{id}), never re-derived here.
        const retainageLines = inv.retainage_lines || [];
        const lineless = retainageLines.length > 0;
        if (lineless) {
            linesHtml = retainageLines.map(r =>
                `<tr><td></td><td>${escapeHtml(r.description)}</td><td class="amount">1</td>
             <td class="amount">${money(r.amount)}</td><td class="amount">${money(r.amount)}</td></tr>`
            ).join('');
        }
        const zeroTotal = lineless && !Number(inv.total) && !Number(inv.tax_amount);
        const held = Number(inv.retainage_held);

        openModal(`${InvoicesPage.viewNoun(inv)} #${inv.invoice_number}`, `
            ${InvoicesPage.logoOptionHtml(settings)}
            <div style="margin-bottom:12px;">
                <strong>${T('Customer')}:</strong> ${escapeHtml(inv.customer_name || '')}<br>
                ${inv.contact_name ? `<strong>Attn:</strong> ${escapeHtml(inv.contact_name)}<br>` : ''}
                <strong>Date:</strong> ${formatDate(inv.date)}<br>
                <strong>Due:</strong> ${formatDate(inv.due_date)}<br>
                ${inv.terms ? `<strong>Terms:</strong> ${escapeHtml(inv.terms)}<br>` : ''}
                ${PaymentTerms.viewHtml(inv)}
                <strong>Status:</strong> ${statusBadge(inv.status)}<br>
                ${inv.po_number ? `<strong>${Terms.isNonprofit() ? 'PO / Award #' : 'PO#'}:</strong> ${escapeHtml(inv.po_number)}<br>` : ''}
            </div>
            <div class="table-container"><table>
                <thead><tr><th scope="col">Item</th><th scope="col">Description</th><th scope="col" class="amount">Qty</th><th scope="col" class="amount">Rate</th><th scope="col" class="amount">Amount</th></tr></thead>
                <tbody>${linesHtml}</tbody>
            </table></div>
            <div class="invoice-totals">
                ${zeroTotal ? '' : `<div class="total-row"><span class="label">Subtotal</span><span class="value">${money(inv.subtotal)}</span></div>
                <div class="total-row"><span class="label">Tax</span><span class="value">${money(inv.tax_amount)}</span></div>
                <div class="total-row grand-total"><span class="label">Total</span><span class="value">${money(inv.total)}</span></div>`}
                ${held > 0 && !lineless ? `<div class="total-row"><span class="label">Retainage withheld this period</span><span class="value">-${money(inv.retainage_held)}</span></div>` : ''}
                ${held < 0 && !lineless ? `<div class="total-row"><span class="label">Retainage reduction this period</span><span class="value">${money((-held).toFixed(2))}</span></div>` : ''}
                ${Number(inv.retainage_released) && !lineless ? `<div class="total-row"><span class="label">Retainage released</span><span class="value">${money(inv.retainage_released)}</span></div>` : ''}
                ${(held || Number(inv.retainage_released)) && !(lineless && inv.status === 'void') ? `<div class="total-row"><span class="label">Current payment due</span><span class="value">${money((Number(inv.total) - Number(inv.retainage_held) + Number(inv.retainage_released)).toFixed(2))}</span></div>` : ''}
                <div class="total-row"><span class="label">Paid</span><span class="value">${money(inv.amount_paid)}</span></div>
                <div class="total-row grand-total"><span class="label">Balance Due</span><span class="value">${money(inv.balance_due)}</span></div>
            </div>
            ${inv.notes ? `<p style="margin-top:12px;color:var(--gray-500);">${escapeHtml(inv.notes)}</p>` : ''}
            ${inv.no_online_payment && featureOn('online_payments') ? `<p class="hint" id="inv-no-online-payment" style="margin-top:12px;">No online payment: this ${T('invoice')} has no pay link, and its emails carry none. Record payments for it under Receive Payments.</p>` : ''}
            <div id="inv-credit-note"></div>
            ${InvoicesPage.appliedMoneyHtml(inv)}
            ${InvoicesPage.linkedPOsPanelHtml(inv)}
            ${InvoicesPage.attachmentsPanelHtml('invoice', inv.id)}
            ${typeof activityPanelHtml === 'undefined' ? '' : activityPanelHtml('invoice', inv.id)}
            <div class="form-actions">
                <button class="btn btn-secondary" data-invoice-logo-action onclick="window.open('/api/invoices/${inv.id}/pdf','_blank')">Save PDF</button>
                ${!inv.is_sales_receipt && InvoicesPage.rateLeftOff() ? `<button class="btn btn-secondary" data-invoice-logo-action title="This copy prints the Rate column, which the template leaves off" onclick="window.open('/api/invoices/${inv.id}/pdf?with_rate=true','_blank')">Save PDF with Rate</button>` : ''}
                <button class="btn btn-secondary" data-invoice-logo-action onclick="window.open('/api/invoices/${inv.id}/print-preview','_blank')">Print</button>
                <button class="btn btn-secondary" onclick="InvoicesPage.duplicate(${inv.id})">Duplicate</button>
                <button class="btn btn-secondary" data-invoice-logo-action onclick="InvoicesPage.emailInvoice(${inv.id})">Email ${InvoicesPage.viewNoun(inv)}</button>
                ${inv.no_online_payment || !featureOn('online_payments') ? '' : `<button class="btn btn-secondary" onclick="InvoicesPage.copyPaymentLink(${inv.id})">Copy Payment Link</button>`}
                ${inv.checkout_provider && inv.status !== 'paid' && inv.status !== 'void' ? `<button class="btn btn-secondary" onclick="InvoicesPage.checkPaymentStatus(${inv.id}, '${inv.checkout_provider}')">Check Payment Status</button>` : ''}
                ${inv.status === 'draft' ? `<button class="btn btn-primary" onclick="InvoicesPage.markSent(${inv.id}, ${InvoicesPage.nounArg(inv)})">Mark Sent</button>` : ''}
                ${inv.status !== 'void' && parseFloat(inv.balance_due) > 0 ? `<button class="btn btn-secondary" onclick="InvoicesPage.showWriteOff(${inv.id}, ${parseFloat(inv.balance_due)}, ${InvoicesPage.nounArg(inv)})">Write Off</button>` : ''}
                ${inv.status !== 'void' ? `<button data-destructive class="btn btn-danger" onclick="InvoicesPage.void(${inv.id}, ${InvoicesPage.nounArg(inv)})">Void ${InvoicesPage.viewNoun(inv)}</button>` : ''}
                <button class="btn btn-secondary" onclick="closeModal()">Close</button>
            </div>`, { fill: true, full: true });
        // the document's own address, so Back returns to the list and the Open group lists it (NEW-164)
        if (App.documentAddress) App.documentAddress(`#/invoices/${Number(id)}`);
        InvoicesPage.loadAttachments('invoice', inv.id);
        InvoicesPage.loadCreditNote(inv);
    },

    // Payments and credit memos applied to this invoice (#1653), each a
    // link to its own document. The rows come from GET /invoices/{id}
    // (applied_money); the link is marked as the row's opener so a
    // double-click opens it too.
    appliedMoneyHtml(inv) {
        const rows = (inv && inv.applied_money) || [];
        if (!rows.length) return '';
        const money = (v) => SalesLines.money(v, inv.currency);
        const link = (r) => {
            const kind = r.kind || '';
            const href = kind === 'payment' ? `#/payments/${Number(r.id)}` : `#/credit-memos/${Number(r.id)}`;
            const word = kind === 'payment' ? 'Payment'
                : kind === 'write_off' ? 'Write-off'
                    : kind === 'discount' ? 'Early-payment credit'
                        : 'Credit memo';
            const num = r.number ? ` ${escapeHtml(r.number)}` : ` #${Number(r.id)}`;
            return `<a href="${href}" data-row-open style="color:var(--text-link); text-decoration:none;">${escapeHtml(word)}${num}</a>`;
        };
        const body = rows.map(r => `<tr>
                <td>${formatDate(r.date)}</td>
                <td>${link(r)}</td>
                <td class="amount">${money(r.amount)}</td>
            </tr>`).join('');
        return `<div class="invoice-applied-money" style="margin-top:16px;">
                <h3 style="font-size:13px; margin-bottom:8px;">Payments and Credit Memos</h3>
                <div class="table-container"><table>
                    <thead><tr><th scope="col">Date</th><th scope="col">Applied by</th><th scope="col" class="amount">Amount</th></tr></thead>
                    <tbody>${body}</tbody>
                </table></div>
            </div>`;
    },

    // Credit the customer already holds — the unapplied part of a payment,
    // a credit memo — can be applied to this invoice from here. The apply
    // existed (Receive Payments, the payment, the customer page), but the
    // invoice, where the balance is looked at, had no way to it (found
    // integrating the 2.17.3 exploratory fixes). Only credit in the
    // invoice's own currency can pay it.
    _usableCredits(inv, credits) {
        if (!credits || !Array.isArray(credits.credits)) return [];
        const code = String(inv.currency || credits.home_currency || '').toUpperCase();
        return credits.credits.filter(c =>
            String(c.currency || '').toUpperCase() === code && (parseFloat(c.available) || 0) > 0);
    },

    async loadCreditNote(inv) {
        const el = $('#inv-credit-note');
        if (!el || inv.status === 'void' || !((parseFloat(inv.balance_due) || 0) > 0)) return;
        let credits;
        try { credits = await API.get(`/customers/${inv.customer_id}/credits`); } catch (e) { return; }
        const usable = InvoicesPage._usableCredits(inv, credits);
        if (!usable.length) return;
        const held = usable.reduce((sum, c) => sum + PaymentsPage._cents(c.available), 0) / 100;
        el.innerHTML = `<div style="margin:12px 0; padding:8px 10px; border-radius:4px; background:#fff4d6; color:#7a5500;">
                ${escapeHtml(Terms.text(`This customer has ${SalesLines.money(held, inv.currency)} in credit not applied to an invoice yet.`))}
                <button type="button" class="btn btn-sm btn-primary" style="margin-left:8px;" onclick="InvoicesPage.showApplyCredit(${inv.id})">Apply Credit</button>
            </div>`;
    },

    // Each usable credit with an amount to take from it, filled oldest first
    // up to what the invoice still owes; any of it can be changed.
    async showApplyCredit(invoiceId) {
        let inv, credits;
        try {
            inv = await API.get(`/invoices/${invoiceId}`);
            credits = await API.get(`/customers/${inv.customer_id}/credits`);
        } catch (err) { toast(err.message, 'error'); return; }
        const usable = InvoicesPage._usableCredits(inv, credits);
        const cents = PaymentsPage._cents;
        const money = (v) => SalesLines.money(v, inv.currency);
        const due = cents(inv.balance_due);
        InvoicesPage._applying = { due, currency: inv.currency, word: InvoicesPage.viewWord(inv) };
        let left = due;
        const rows = usable.map(c => {
            const take = Math.max(0, Math.min(left, cents(c.available)));
            left -= take;
            const label = PaymentsPage._creditLabel(c);
            return `<tr>
                <td>${escapeHtml(label)}</td>
                <td class="amount">${money(c.available)}</td>
                <td><input class="credit-take money" data-kind="${escapeHtml(c.kind)}" data-id="${c.id}" data-max="${c.available}" data-label="${escapeHtml(label)}"
                    type="number" step="any" value="${take > 0 ? (take / 100).toFixed(2) : ''}"
                    aria-label="Apply from ${escapeHtml(label)}" oninput="InvoicesPage._applyCreditStatus()" style="width:100px;"></td>
            </tr>`;
        }).join('');
        openModal(`Apply Credit to ${InvoicesPage.viewNoun(inv)} #${inv.invoice_number}`, `
            <form onsubmit="InvoicesPage.saveApplyCredit(event, ${inv.id})" data-amount-form>
                <p style="margin-bottom:8px;">${escapeHtml(inv.customer_name || '')} owes <strong>${money(inv.balance_due)}</strong> on this ${InvoicesPage.viewWord(inv)}.</p>
                ${usable.length ? `<div class="table-container"><table><thead><tr>
                    <th scope="col">Credit</th><th scope="col" class="amount">Available</th><th scope="col" class="amount">Apply</th>
                </tr></thead><tbody>${rows}</tbody></table></div>
                <div id="apply-credit-status" style="margin-top:8px; font-size:13px;"></div>`
                : `<p style="color:var(--gray-400);">${Terms.text('This customer has no credit in this currency to apply.')}</p>`}
                <div class="form-actions">
                    <button type="button" class="btn btn-secondary" onclick="InvoicesPage.view(${inv.id})">Cancel</button>
                    ${usable.length ? '<button type="submit" class="btn btn-primary">Apply Credit</button>' : ''}
                </div>
            </form>`);
        InvoicesPage._applyCreditStatus();
    },

    // What the amounts come to against what the invoice owes, as they are typed.
    _applyCreditStatus() {
        const el = $('#apply-credit-status');
        const state = InvoicesPage._applying;
        if (!el || !state) return;
        const money = (c) => SalesLines.money(c / 100, state.currency);
        let used = 0, over = false;
        $$('.credit-take').forEach(input => {
            const c = PaymentsPage._cents(input.value);
            used += c;
            if (c > PaymentsPage._cents(input.dataset.max)) over = true;
        });
        const bad = over || used > state.due;
        el.style.color = bad ? 'var(--text-danger)' : 'var(--gray-600)';
        el.textContent = over
            ? 'One of the amounts is more than that credit has left.'
            : used > state.due
                ? `That is ${money(used - state.due)} more than the ${state.word || T('invoice')} owes.`
                : `Applying ${money(used)}; ${money(state.due - used)} still due.`;
    },

    // One request per credit. Every row is checked before anything is sent
    // (#803, as the Apply Credit dialogs since #747): a credit over what it
    // has, or the rows together over what the invoice owes, is refused whole
    // with the row named. A refusal part-way stops there, says what was
    // applied before it, and opens the dialog again on what remains, so a
    // second Apply never sends a credit the server already took.
    async saveApplyCredit(e, invoiceId) {
        e.preventDefault();
        const form = e.target;
        // a figure finer than a cent, or a minus, at its box (#1442)
        if (AmountProblem.rows(form, $$('.credit-take'))) return;
        const state = InvoicesPage._applying || {};
        const money = (v) => SalesLines.money(v, state.currency);
        const picks = [];
        let total = 0;
        for (const input of $$('.credit-take')) {
            const c = PaymentsPage._cents(input.value);
            if (c <= 0) continue;
            const label = input.dataset.label || `Credit ${input.dataset.id}`;
            if (input.dataset.max !== undefined && c > PaymentsPage._cents(input.dataset.max)) {
                const said = `${label}: ${money(c / 100)} is more than the ${money(input.dataset.max)} it has left. Nothing was applied.`;
                AmountProblem.say(form, input, said);
                toast(said, 'error');
                return;
            }
            total += c;
            picks.push({ kind: input.dataset.kind, id: parseInt(input.dataset.id), amount: c / 100, label });
        }
        if (!picks.length) { toast('Enter an amount to apply', 'error'); return; }
        if (typeof state.due === 'number' && total > state.due) {
            toast(`${money(total / 100)} is more than the ${money(state.due / 100)} the ${state.word || T('invoice')} owes. Nothing was applied.`, 'error');
            return;
        }
        const applied = [];
        for (const p of picks) {
            try {
                await PaymentsPage.applyCredit(p.kind, p.id, [{ invoice_id: invoiceId, amount: p.amount }]);
            } catch (err) {
                const before = applied.map(a => `${money(a.amount)} from ${a.label}`);
                toast(PaymentsPage._stoppedAt(p.label, err, before), 'error');
                if (applied.length) await InvoicesPage.showApplyCredit(invoiceId);
                return;
            }
            applied.push(p);
        }
        toast('Credit applied');
        App.refresh();
    },

    logoOptionHtml(settings) {
        if (!settings.company_logo_path) return '';
        const enabled = settings.invoice_show_logo !== 'false';
        // A company setting: the server takes Settings changes from an
        // administrator only, so another sign-in sees it locked, and why.
        // Marked data-admin as well, for a view opened before the role is
        // known (App.adminPass locks it then).
        const canChange = !App.role || App.role === 'admin';
        return `<div class="invoice-logo-option">
            <img class="invoice-logo-preview" src="${escapeHtml(settings.company_logo_path)}" alt="Company logo" ${enabled ? '' : 'hidden'}>
            <div>
                <label for="inv-show-logo">
                    <input id="inv-show-logo" type="checkbox" data-admin ${enabled ? 'checked' : ''} ${canChange ? '' : 'disabled'} onchange="InvoicesPage.setLogoOption(this)">
                    Show company logo on invoices
                    ${canChange ? hint('Applies to all invoices: PDF, Print, and emailed attachments. Changes save immediately.', 'Show company logo on invoices') : ''}
                </label>
                ${canChange ? '' : '<div class="invoice-logo-help">Applies to all invoices. Only an administrator can change this, in Settings.</div>'}
                <div class="invoice-logo-status" role="status" aria-live="polite"></div>
            </div>
        </div>`;
    },

    async setLogoOption(input) {
        const enabled = input.checked;
        const option = input.closest('.invoice-logo-option');
        const preview = option.querySelector('.invoice-logo-preview');
        const status = option.querySelector('.invoice-logo-status');
        // Keep document actions from using the previous preference while saving.
        const actions = Array.from(input.closest('#modal-body').querySelectorAll('[data-invoice-logo-action]'))
            .map(button => ({ button, disabled: button.disabled }));
        input.disabled = true;
        actions.forEach(({ button }) => { button.disabled = true; });
        status.classList.remove('invoice-logo-error');
        status.textContent = 'Saving logo option…';
        try {
            await API.put('/settings', { invoice_show_logo: String(enabled) });
            App.settings.invoice_show_logo = String(enabled);
            preview.hidden = !enabled;
            status.textContent = 'Saved for all invoices.';
        } catch (err) {
            input.checked = !enabled;
            status.classList.add('invoice-logo-error');
            status.textContent = `Could not save logo option: ${err.message}`;
        } finally {
            input.disabled = false;
            actions.forEach(({ button, disabled }) => { button.disabled = disabled; });
        }
    },

    // `noun` is the document's name as its window gives it (viewNoun)
    async void(id, noun = T('Invoice')) {
        if (!confirm(`Void this ${noun.toLowerCase()}? This cannot be undone.`)) return;
        try {
            const r = await API.post(`/invoices/${id}/void`);
            toast(`${noun} voided`);
            // where the balance went: one carried over from QuickBooks Online
            if (r && r.notice) toast(r.notice);
            App.refresh();
        } catch (err) { toast(err.message, 'error'); }
    },

    async markSent(id, noun = T('Invoice')) {
        try {
            await API.post(`/invoices/${id}/send`);
            toast(`${noun} marked as sent`);
            App.refresh();
        } catch (err) { toast(err.message, 'error'); }
    },

    async duplicate(id) {
        try {
            const inv = await SalesLines.sendAllowingZero(flags =>
                API.post(`/invoices/${id}/duplicate`, Object.keys(flags).length ? flags : undefined));
            if (!inv) return;
            toast(`Duplicated as ${InvoicesPage.viewNoun(inv)} #${inv.invoice_number}`);
            // another customer's job stored on the original was left off
            if (inv.jobs_left_off && inv.jobs_left_off.length) toast(JobPicker.leftOffNote(inv.jobs_left_off), 'info');
            closeModal();
            App.navigate('#/invoices');
        } catch (err) { toast(err.message, 'error'); }
    },

    async copyPaymentLink(id) {
        let data;
        try {
            // POST makes the link when the invoice has none and answers the
            // same one after (#659); a GET only reads one that exists.
            data = await API.post(`/payments/payment-link/${id}`);
        } catch (err) { toast(err.message, 'error'); return; }
        // Fetching the link and copying it fail for unrelated reasons, and
        // reporting a clipboard refusal as an API error sent people looking
        // in the wrong place.
        return copyToClipboard(data.url, 'Payment link');
    },

    // Desktop-mode fallback: webhooks can't reach 127.0.0.1, so poll the
    // provider for the invoice's last checkout and record it if captured.
    async checkPaymentStatus(id, provider) {
        try {
            const data = await API.post(`/payments/${provider || 'stripe'}/check-status/${id}`);
            if (data.status === 'payment_recorded') {
                toastPosted('Payment received and recorded');
                closeModal();
                App.navigate('#/invoices');
            } else if (data.status === 'already_processed') {
                toast('Payment was already recorded');
            } else if (data.status === 'no_checkout') {
                toast('No checkout has been started for this invoice');
            } else {
                toast(`Not paid yet (provider status: ${data.provider_status || 'unknown'})`);
            }
        } catch (err) { toast(err.message, 'error'); }
    },

    // Settings, Invoice Template, prints no Rate column
    rateLeftOff() {
        try {
            const t = JSON.parse((App.settings || {}).invoice_template || '{}');
            return Array.isArray(t.columns) && !t.columns.some(c => c.key === 'rate');
        } catch (err) { return false; }
    },

    async emailInvoice(id) {
        const inv = await API.get(`/invoices/${id}`);
        // The invoice has no address of its own; send to the customer's. It
        // read a field the invoice never had, so the box was always empty (W-L3).
        // The customer's contacts that receive invoices start in the CC
        // box (#1231); with no email on the customer, the first of them is
        // the recipient. Either box can be changed before sending.
        const sendTo = await ContactsPanel.sendTo(inv.customer_id, 'invoice');
        const email = sendTo.to;
        // titled, and toasted once sent, by the document's own name: a
        // nonprofit's program-fee invoice is an Invoice, a donation receipt
        // a Donation Receipt
        const noun = InvoicesPage.viewNoun(inv);
        openModal(`Email ${noun}`, `
            <form onsubmit="InvoicesPage.sendEmail(event, ${id}, ${InvoicesPage.nounArg(inv)})" data-sends-email>
                <div class="form-grid">
                    <div class="form-group full-width"><label>Recipient Email *</label>
                        <input name="recipient" type="email" required value="${escapeHtml(email)}"></div>
                    <div class="form-group"><label>CC ${hint('Optional. Separate addresses with commas.', 'CC')}</label>
                        <input name="cc" placeholder="office@example.com" value="${escapeHtml(sendTo.cc)}"></div>
                    <div class="form-group"><label>BCC ${hint('Optional. Hidden from the recipient.', 'BCC')}</label>
                        <input name="bcc" placeholder="books@example.com"></div>
                    <div class="form-group full-width"><label>Subject</label>
                        <input name="subject" placeholder="Loading from your template…"></div>
                    <div class="form-group full-width"><label>Message ${hint('Appears at the top of the email. Leave it blank to send your template as it is.', 'Message')}</label>
                        <textarea name="message" oninput="InvoicesPage.queueEmailPreview(${id})"></textarea></div>
                </div>
                <details style="margin-top:4px;" open>
                    <summary style="cursor:pointer; font-size:12px; font-weight:600;">Preview — this is what will be sent</summary>
                    <div id="email-preview" style="border:1px solid var(--border); border-radius:4px; padding:10px; margin-top:6px; max-height:260px; overflow:auto; background:#fff; color:#333;">
                        <em>Loading…</em>
                    </div>
                </details>
                <div class="form-actions">
                    <button type="button" class="btn btn-secondary" onclick="closeModal()">Cancel</button>
                    <button type="submit" class="btn btn-primary">Send Email</button>
                </div>
            </form>`);
        InvoicesPage.refreshEmailPreview(id, true);
    },

    // The preview is rendered by the SAME server code that sends, so what an
    // operator reads here is what the customer receives. Before #140 the
    // dialog showed a hardcoded subject and the saved template was never
    // loaded at all — so there was nothing to preview and no way to tell.
    _previewTimer: null,

    queueEmailPreview(id) {
        clearTimeout(InvoicesPage._previewTimer);
        InvoicesPage._previewTimer = setTimeout(() => InvoicesPage.refreshEmailPreview(id), 350);
    },

    async refreshEmailPreview(id, fillSubject = false) {
        const form = $('#modal-body form');
        if (!form) return;
        const target = $('#email-preview');
        try {
            const out = await API.post(`/invoices/${id}/email-preview`, {
                recipient: form.recipient.value || null,
                subject: fillSubject ? null : (form.subject.value || null),
                message: form.message.value || null,
            }, { readOnly: true });
            if (fillSubject && !form.subject.value) form.subject.value = out.subject;
            if (target) target.innerHTML = out.html_body;
        } catch (err) {
            if (target) target.textContent = `Preview unavailable: ${err.message}`;
        }
    },

    async sendEmail(e, id, noun = T('Invoice')) {
        e.preventDefault();
        const form = e.target;
        try {
            const res = await API.post(`/invoices/${id}/email`, {
                recipient: form.recipient.value,
                cc: form.cc.value.trim() || null,
                bcc: form.bcc.value.trim() || null,
                subject: form.subject.value,
                message: form.message.value,
            });
            // a copy the mail server refused is said with it
            toast(res && res.note ? `${noun} emailed. ${res.note}` : `${noun} emailed`,
                res && res.note ? 'warning' : 'success');
            closeModal();
        } catch (err) {
            // An administrator is offered the Recent sends section, where the
            // failure and its reason are listed (#447). Anyone else cannot
            // open it; the server's message says an administrator can see
            // why, so the toast offers no link.
            if (App.isAdmin()) {
                toastAction(err.message, 'Recent sends', () => {
                    try { sessionStorage.setItem('settings_focus', 'settings-h-email-recent-sends'); } catch (e) {}
                    App.navigate('#/settings');
                }, 8000, null, { type: 'error' });
            } else {
                toast(err.message, 'error');
            }
        }
    },

    lineCount: 0,
    _customers: [],
    _messages: [],

    // A saved message copies its text into Notes, where it can still be
    // edited; the invoice keeps the text, not the choice (#392). Picking a
    // message replaces Notes when they are empty or still hold a saved
    // message's text as it is; when they hold something typed by hand the
    // chosen text is appended on a new line, so nothing is thrown away.
    // "(none)" clears Notes only when they hold a saved message's text.
    messageChosen(id) {
        const notes = $('#invoice-form [name="notes"]');
        if (!notes) return;
        const current = notes.value.trim();
        const isSaved = current === '' || InvoicesPage._messages.some(m => m.body.trim() === current);
        const chosen = InvoicesPage._messages.find(m => String(m.id) === String(id));
        if (chosen) {
            notes.value = isSaved ? chosen.body : `${notes.value.replace(/\s+$/, '')}\n${chosen.body}`;
            return;
        }
        if (isSaved && current !== '') notes.value = '';
    },

    // The date a new invoice starts on: Save & New sets it to the date just
    // used (#1316), and the form takes it once; otherwise today.
    _startDate: null,
    // opts.jobId: a new invoice opened from a job's page starts on that job
    async showForm(id = null, prefillCustomerId = null, opts = {}) {
        const startDate = id ? null : InvoicesPage._startDate;
        InvoicesPage._startDate = null;
        const [customers, items, settings, messages] = await Promise.all([
            API.get('/customers?active_only=true&tree=1'),
            API.get('/items?active_only=true'),
            API.get('/settings'),
            // the saved messages (#392); the form works without the list
            API.get('/invoice-messages').catch(() => []),
            PaymentTerms.load(),
        ]);
        InvoicesPage._messages = messages;
        const defaultMessage = messages.find(m => m.is_default);

        let inv = {
            customer_id: prefillCustomerId || '',
            date: startDate || todayISO(),
            terms: settings.default_terms || 'Net 30',
            po_number: '',
            contact_id: null,
            tax_rate: (parseFloat(settings.default_tax_rate || '0') || 0) / 100,
            // a new invoice starts with the default message; with none, the
            // Default Invoice Notes setting as before
            notes: defaultMessage ? defaultMessage.body : (settings.invoice_notes || ''),
            lines: [],
        };
        // opened from a job (Bill job costs, #1206): the job is chosen
        if (!id && opts && opts.jobId) inv.job_id = opts.jobId;
        if (id) inv = await API.get(`/invoices/${id}`);
        if (id) await ItemQuickAdd.hold(items, inv.lines);  // an item made inactive since stays on its line
        // Bill job costs (#1206): what the Job costs to bill panel starts with
        InvoicesPage._jobCosts = [];
        InvoicesPage._jobCostSettings = {
            item: settings.job_cost_item_id || '',
            markupItem: settings.job_cost_markup_item_id || '',
            markup: settings.job_cost_markup_pct || '',
            autoOpen: settings.job_cost_auto_open !== 'false',
            home: (settings.home_currency || 'USD').toUpperCase(),
        };
        // the invoice being edited, whose own terms answer by its own rule
        InvoicesPage._formInvoiceId = id || null;
        // A tax amount with no rate behind it (QuickBooks Online's, when its
        // tax lines don't make one rate) stays as it is when the invoice is
        // saved, as the server keeps it, until a rate is entered.
        InvoicesPage._keptTax = id && !(parseFloat(inv.tax_rate) > 0) && parseFloat(inv.tax_amount) > 0
            ? parseFloat(inv.tax_amount) : null;
        // what the invoice owed before this edit, for the credit-limit check
        InvoicesPage._editing = id ? { total: parseFloat(inv.total) || 0, paid: parseFloat(inv.amount_paid) || 0 } : null;
        InvoicesPage._jobCostNotes = {};
        const classGroup = await classFormGroupHtml(inv.class_id);
        const numberGroup = id || typeof DocNumber === 'undefined' ? '' : DocNumber.html('invoice_number', `${T('Invoice')} #`, await DocNumber.next('/invoices'));
        const billToGroup = typeof BillTo === 'undefined' ? '' : BillTo.html(inv);
        const jobGroup = await jobFormGroupHtml(inv.job_id, 'inv-customer-select');
        if (InvoicesPage.lineClasses()) await Nonprofit.loadFunds();
        // construction: a line's cost code and type (#1055)
        if (InvoicesPage.costCells()) await SalesCost.load();
        // Nonprofit: a pledge prints as one; program fees and rentals stay invoices
        const pledgeGroup = Terms.isNonprofit() ? `<div class="form-group"><label>Document</label><label style="font-weight:normal;"><input type="checkbox" name="is_pledge" ${InvoicesPage.pledgeStarts(id, inv, opts) ? 'checked' : ''} onchange="InvoicesPage.pledgeToggled(this.checked, ${id})"> This is a pledge (prints as PLEDGE)</label></div>` : '';
        // No online payment (#1295): no pay link, no Pay Online in its emails
        const onlineGroup = noOnlinePaymentGroupHtml(inv.no_online_payment, 'Paid some other way: no pay link is made for it and its emails carry none. Payments are entered under Receive Payments.');
        if (inv.lines.length === 0) inv.lines = [{ item_id: '', description: '', quantity: 1, rate: 0 }];

        InvoicesPage.lineCount = inv.lines.length;
        InvoicesPage._items = items;
        InvoicesPage._customers = customers;

        const custOpts = customers.map(c => `<option value="${c.id}" ${inv.customer_id==c.id?'selected':''}>${escapeHtml(customerLabel(c))}</option>`).join('');

        PendingFiles.reset();  // files attached before the first save (#881)
        // Nonprofit: the title and Save button name what the pledge box makes
        const pledgeOn = Terms.isNonprofit() ? InvoicesPage.pledgeStarts(id, inv, opts) : false;
        openModal(InvoicesPage.formTitle(id, pledgeOn), `
            <form id="invoice-form" aria-labelledby="modal-title" data-skip-to="#inv-lines" data-skip-text="Skip to the line items" onsubmit="InvoicesPage.save(event, ${id})">
                ${InvoicesPage.logoOptionHtml(settings)}
                <div class="form-grid">
                    <div class="customer-job">
                    <div class="form-group"><label>${T('Customer')} *</label>
                        <select name="customer_id" id="inv-customer-select" required onchange="InvoicesPage.customerSelected(this.value)"><option value="">Select...</option><option value="__new__">+ ${T('New Customer')}</option>${custOpts}</select>
                        <div id="inv-new-customer-form" style="display:none; margin-top:8px; padding:8px; border:1px solid var(--gray-300); border-radius:4px; background:var(--primary-light);">
                            <div style="font-weight:700; font-size:11px; margin-bottom:6px;">Quick Add ${T('Customer')}</div>
                            <input id="inv-new-cust-name" placeholder="Name *" aria-label="${T('Customer')} name" aria-required="true" style="width:100%; margin-bottom:4px;">
                            <input id="inv-new-cust-email" placeholder="Email" style="width:100%; margin-bottom:4px;">
                            <input id="inv-new-cust-phone" placeholder="Phone" style="width:100%; margin-bottom:4px;">
                            <div style="display:flex; gap:6px;">
                                <button type="button" class="btn btn-sm btn-primary" onclick="InvoicesPage.saveNewCustomer()">Save</button>
                                <button type="button" class="btn btn-sm btn-secondary" onclick="InvoicesPage.cancelNewCustomer()">Cancel</button>
                            </div>
                        </div></div>
                    ${jobGroup}</div>
                    ${numberGroup}
                    <div class="form-group"><label>Date *</label>
                        <input name="date" type="date" required value="${inv.date}"
                            onchange="InvoicesPage._recomputeDueDate()"></div>
                    <div class="form-group"><label>Terms</label>
                        <select name="terms" id="invoice-terms"
                            onchange="InvoicesPage._recomputeDueDate()">
                            ${PaymentTerms.optionsHtml(inv.terms, null, !id || inv.payment_term_id != null)}
                        </select>
                        <div class="hint" id="invoice-terms-hint">${PaymentTerms.hintHtml({ note: inv.terms_note, discount_line: inv.discount_line })}</div></div>
                    ${PaymentTerms.dueHtml('invoice-due-date', inv.due_date, 'InvoicesPage._recomputeDueDate()')}
                    <div class="form-group"><label>${Terms.isNonprofit() ? 'PO / Award #' : 'PO #'}</label>
                        <input name="po_number" value="${escapeHtml(inv.po_number || '')}"></div>
                    <div class="form-group"><label for="inv-contact-select">Attn:</label>
                        <select name="contact_id" id="inv-contact-select">${InvoicesPage.contactOptions(inv.customer_id, inv.contact_id, inv.contact_name)}</select></div>
                    ${billToGroup}
                    ${classGroup}${TaxExempt.switchHtml(!!inv.tax_exempt, 'InvoicesPage.recalc()')}${pledgeGroup}${onlineGroup}
                    ${currencyFormGroupsHtml(inv.currency, inv.exchange_rate)}
                    <div class="form-group"><label>Sales Tax Rate (%)</label>
                        <input name="tax_rate" type="number" step="0.0001" value="${+((inv.tax_rate || 0) * 100).toFixed(4)}"
                            oninput="InvoicesPage.recalc()">
                        ${InvoicesPage._keptTax != null ? `<div class="hint" id="inv-kept-tax">Tax stays at ${formatCurrency(InvoicesPage._keptTax)}, the amount it came in with. Enter a rate to work it out instead, or untick Tax on the lines for none.</div>` : ''}</div>
                </div>
                <h3 style="margin:16px 0 8px; font-size:14px; color:var(--gray-600);">Line Items</h3>
                <table class="line-items-table">
                    <thead><tr>
                        <th scope="col">Item</th><th scope="col">Description</th>${InvoicesPage.lineClasses() ? Nonprofit.classHeadHtml() : ''}${InvoicesPage.costCells() ? SalesCost.headHtml() : ''}<th scope="col" class="col-qty">Qty</th>
                        <th scope="col" class="col-rate">Rate</th><th scope="col" title="Sales tax applies to this line">Tax</th><th scope="col" class="col-amount">Amount</th><th scope="col" class="col-actions"></th>
                    </tr></thead>
                    <tbody id="inv-lines">
                        ${inv.lines.map((l, i) => InvoicesPage.lineRowHtml(i, l, items)).join('')}
                    </tbody>
                </table>
                <div>
                <button type="button" class="btn btn-sm btn-secondary" style="margin-top:8px;" onclick="InvoicesPage.addLine()">+ Add Line</button>
                <button type="button" class="btn btn-sm btn-secondary" id="inv-add-job-costs" style="margin-top:8px;" data-write hidden aria-expanded="false" aria-controls="inv-job-costs" onclick="InvoicesPage.jobCostButton()">Billable costs</button>
                <button type="button" class="btn btn-sm btn-secondary" id="inv-mark-cost-plus" style="margin-top:8px;" data-write hidden title="Bill this job for time and material" onclick="InvoicesPage.markCostPlus()">This is a cost-plus job</button>
                </div>
                <div id="inv-job-costs" role="group" aria-labelledby="inv-job-costs-h" hidden style="margin-top:10px; padding:10px; border:1px solid var(--gray-300); border-radius:4px;"></div>
                <div class="invoice-totals" id="inv-totals">
                    <div class="total-row"><span class="label">Subtotal</span><span class="value" id="inv-subtotal">$0.00</span></div>
                    <div class="total-row"><span class="label">Tax</span><span class="value" id="inv-tax">$0.00</span></div>
                    <div class="total-row grand-total"><span class="label">Total</span><span class="value" id="inv-total">$0.00</span></div>
                </div>
                ${messages.length ? `<div class="form-group" style="margin-top:12px;"><label>Message</label>
                    <select name="message_id" id="inv-message-select" onchange="InvoicesPage.messageChosen(this.value)">
                        <option value="">(none)</option>
                        ${messages.map(m => `<option value="${m.id}" ${(inv.notes || '').trim() === m.body.trim() ? 'selected' : ''}>${escapeHtml(m.name)}</option>`).join('')}
                    </select></div>` : ''}
                <div class="form-group" style="margin-top:12px;"><label>Notes</label>
                    <textarea name="notes">${escapeHtml(inv.notes || '')}</textarea></div>
                ${id ? '' : PendingFiles.stripHtml()}
                ${id ? '' : `<div class="hint" id="inv-create-note">Creating this <span data-doc-noun>${InvoicesPage.noun(pledgeOn)}</span> posts it to the books now; Draft means not yet marked sent. Items tracked in inventory come out of stock when it is created.</div>`}
                <div class="form-actions">
                    <button type="button" class="btn btn-secondary" onclick="closeModal()">Cancel</button>
                    <button type="submit" class="btn btn-primary" data-invoice-logo-action${id ? '' : ' aria-describedby="inv-create-note"'}>Save ${InvoicesPage.saveNoun(pledgeOn)}</button>
                    ${id || typeof SaveAndNew === 'undefined' ? '' : SaveAndNew.html(InvoicesPage.noun(pledgeOn))}
                </div>
            </form>`, { fill: true, full: true, onClose: () => PendingFiles.discard() });
        if (!id && inv.customer_id) InvoicesPage.customerSelected(inv.customer_id);
        // the Tax exempt switch follows a change of job (#864)
        TaxExempt.watchJob($('#invoice-form'), () => InvoicesPage.recalc());
        // opened from a job's page: the switch starts at that job's
        if (!id && inv.job_id && Terms.isNonprofit()) TaxExempt.followJob($('#invoice-form'), () => InvoicesPage.recalc());
        // the totals carry the document's currency; follow a change of it
        $('#invoice-form [name="currency"]')?.addEventListener('change', () => InvoicesPage.recalc());
        // the job costs waiting follow the customer, the job and the currency (#1206)
        for (const name of ['customer_id', 'job_id', 'currency']) {
            $(`#invoice-form [name="${name}"]`)?.addEventListener('change', () => InvoicesPage.refreshJobCosts());
        }
        typeof LineOrder !== 'undefined' && LineOrder.attach('#inv-lines', { add: () => InvoicesPage.addLine(), changed: () => InvoicesPage.recalc() });
        InvoicesPage.recalc();
        // Populate due_date for fresh invoices that don't already have one;
        // one the form opens with that its terms don't give was set by hand
        // and stays (#1496).
        InvoicesPage._recomputeDueDate(true);
        // A pay application's invoice is changed on the application, not here:
        // only the notes and No online payment are editable (the server
        // refuses the rest, #576, #1295).
        InvoicesPage._payAppInvoice = !!inv.pay_application_id;
        if (!InvoicesPage._payAppInvoice) {
            const waiting = InvoicesPage.refreshJobCosts().catch(() => {});
            if (opts && opts.openJobCosts) waiting.then(() => InvoicesPage.openJobCosts());
        }
        if (InvoicesPage._payAppInvoice) {
            $$('#invoice-form input, #invoice-form select, #invoice-form textarea, #invoice-form button[type="button"]').forEach(el => {
                if (el.name !== 'notes' && el.name !== 'no_online_payment' && !/Cancel/.test(el.textContent || '')) el.disabled = true;
            });
            $('#invoice-form .form-actions').insertAdjacentHTML('beforebegin',
                '<div class="form-hint">This invoice comes from a payment application. Change the application to change the amounts; only the notes and No online payment can be edited here.</div>');
        }
    },

    // The contacts the invoice's customer has, for its Attn picker (#1231).
    contactOptions(customerId, selectedId = '', savedName = '') {
        if (typeof ContactsPanel === 'undefined') return '<option value="">None</option>';
        return ContactsPanel.contactOptions(InvoicesPage._customers, customerId, selectedId, savedName);
    },

    customerSelected(customerId) {
        setTimeout(() => InvoicesPage.recalc(), 0);
        if (customerId === '__new__') {
            const form = $('#inv-new-customer-form');
            if (form) form.style.display = 'block';
            return;
        }
        const ncf = $('#inv-new-customer-form');
        if (ncf) ncf.style.display = 'none';
        const contactSel = $('#inv-contact-select');
        if (contactSel) contactSel.innerHTML = InvoicesPage.contactOptions(customerId, '');
        if (typeof BillTo !== 'undefined') BillTo.fill($('#invoice-form'), InvoicesPage._customers, customerId);
        const customer = InvoicesPage._customers.find(c => c.id == customerId);
        const termsField = $('#invoice-terms');
        if (customer && termsField && customer.terms) {
            PaymentTerms.choose(termsField, customer.terms);
            // Setting .value programmatically does NOT fire 'change', so the
            // due-date wouldn't recompute on its own — leaving the form with
            // (e.g.) Net 60 terms but a Net 30 due date. Recompute explicitly.
            InvoicesPage._recomputeDueDate();
        }
    },

    async saveNewCustomer() {
        const name = $('#inv-new-cust-name').value.trim();
        if (!name) { toast(`${T('Customer')} name is required`, 'error'); return; }
        try {
            const cust = await API.post('/customers', {
                name, email: $('#inv-new-cust-email').value.trim() || null,
                phone: $('#inv-new-cust-phone').value.trim() || null,
            });
            InvoicesPage._customers.push(cust);
            const sel = $('#inv-customer-select');
            const opt = document.createElement('option');
            opt.value = cust.id; opt.textContent = cust.name; opt.selected = true;
            sel.appendChild(opt);
            const contactSel = $('#inv-contact-select');
            if (contactSel) contactSel.innerHTML = InvoicesPage.contactOptions(cust.id, '');
            $('#inv-new-customer-form').style.display = 'none';
            if (typeof BillTo !== 'undefined') BillTo.fill($('#invoice-form'), InvoicesPage._customers, cust.id);
            InvoicesPage.refreshJobCosts();
            toast(`${T('Customer')} "${cust.name}" created`);
        } catch (err) { toast(err.message, 'error'); }
    },

    cancelNewCustomer() {
        $('#inv-new-customer-form').style.display = 'none';
        $('#inv-customer-select').value = '';
    },

    // The line Class cell is the shared helper in utils.js (#243); the form
    // still renders where that helper is not loaded (the node probes build a
    // bare page from invoices.js alone), as it did before the cell existed.
    lineClasses() { return typeof Nonprofit !== 'undefined' && !!Nonprofit.classCellHtml; },
    // The line's cost code and type cells (#1055), the shared helper in
    // utils.js; a bare page without it keeps them on the row's attributes.
    costCells() { return typeof SalesCost !== 'undefined'; },
    // A line's class for the payload: the cell's choice where one is drawn,
    // else the class the line already carries (data-class-id), so an edit
    // where no cell is drawn keeps a stored class.
    lineClassFromRow(row) {
        if (row.querySelector('.line-class-fund')) return Nonprofit.fundFromRow(row, 'line-class');
        return row.dataset.classId ? parseInt(row.dataset.classId) : null;
    },

    // The line's cost code and type for the payload (#1055): the cells'
    // choice while a job is chosen, else what the line already carries.
    lineCostFromRow(row, form) {
        if (InvoicesPage.costCells()) return SalesCost.fromRow(row, form);
        return {
            cost_code_id: row.dataset.costCodeId ? parseInt(row.dataset.costCodeId) : null,
            cost_type: row.dataset.costType || null,
        };
    },

    // A line with a negative price is a discount a QuickBooks Online invoice
    // came in with (a discount item, or a negative line of its own): its
    // price box takes a negative number, so the invoice saves as it is.
    lineRowHtml(idx, line, items) {
        // The form has no line job cell, but a line may carry one (job
        // costing, the API). Keep it on the row so an edit sends it back
        // instead of stripping it from the line and its posting. The class
        // has a cell of its own (#243), and in construction mode the cost
        // code and type do (#1055); the data attributes still hold them
        // where no cell is drawn.
        const dim = (v) => (v == null ? '' : escapeHtml(String(v)));
        const costAttrs = InvoicesPage.costCells() ? SalesCost.dataAttrs(line) : `data-cost-code-id="${dim(line.cost_code_id)}" data-cost-type="${dim(line.cost_type)}"`;
        // Bill job costs (#1206): the costs the line bills ride on the row, so
        // a save sends them back and removing the row lets them go
        const billed = (line.billed_costs || []).length ? line.billed_costs : null;
        const billedAttr = billed ? ` data-billed-costs="${escapeHtml(JSON.stringify(billed))}"` : '';
        const billedBadge = billed ? ` <span class="badge line-job-cost" style="font-size:9px" title="${escapeHtml(Terms.text('This line bills a job cost. Remove the line to bill the cost later.'))}">${escapeHtml(Terms.text('job cost'))}</span>` : '';
        return `<tr data-line="${idx}" data-job-id="${dim(line.job_id)}" data-class-id="${dim(line.class_id)}" ${costAttrs}${billedAttr}>
            <td><select class="line-item" onchange="InvoicesPage.itemSelected(${idx})">
                ${ItemQuickAdd.options(items, line.item_id)}</select></td>
            <td><input class="line-desc" value="${escapeHtml(line.description || '')}">${billedBadge}</td>
            ${InvoicesPage.lineClasses() ? Nonprofit.classCellHtml('line-class', line.class_id) : ''}
            ${InvoicesPage.costCells() ? SalesCost.cellHtml(line) : ''}
            <td><input class="line-qty" type="number" step="0.0001" value="${line.quantity || 1}" oninput="InvoicesPage.recalc()">${SalesLines.onHandHtml(line.item_id, items)}</td>
            <td><input class="line-rate money" type="number" step="0.0001" ${Number(line.rate) < 0 || items.some(i => i.is_discount && i.id == line.item_id) ? '' : 'min="0" '}value="${Number(line.rate) || 0}" oninput="InvoicesPage.recalc()"></td>
            <td style="text-align:center"><input type="checkbox" class="line-taxable" title="Sales tax applies to this line" ${TaxDefault.checked(line)} onchange="InvoicesPage.recalc()"></td>
            <td class="col-amount line-amount">${formatCurrency((line.quantity||1) * (line.rate||0))}</td>
            <td><button type="button" class="btn btn-sm btn-danger" aria-label="Remove line" onclick="InvoicesPage.removeLine(${idx})">X</button></td>
        </tr>`;
    },

    addLine() {
        const tbody = $('#inv-lines');
        const idx = InvoicesPage.lineCount++;
        tbody.insertAdjacentHTML('beforeend', InvoicesPage.lineRowHtml(idx, {}, InvoicesPage._items));
        InvoicesPage.recalc();
    },

    removeLine(idx) {
        const row = $(`[data-line="${idx}"]`);
        // the shared Remove line: names follow, and the keyboard stays on the form
        if (!row || !LineOrder.removeLine(row, () => InvoicesPage.recalc())) InvoicesPage.recalc();
        // a job cost the line billed is waiting again (#1206)
        InvoicesPage.showJobCostCount();
    },

    // ── Bill job costs (#1206) ──────────────────────────────────────────
    // The costs marked billable on the customer's jobs, picked onto the
    // invoice as lines. "Billable costs (N)" shows once a customer is chosen;
    // it opens the Job costs to bill panel inside the form, which opens by
    // itself on a new invoice for a job with some waiting.

    // The costs a row of the form bills: [{bill_line_id, transaction_line_id, amount, markup_pct}]
    rowBilledCosts(row) {
        try { return JSON.parse((row.dataset && row.dataset.billedCosts) || '[]'); } catch (e) { return []; }
    },

    jobCostKey(c) {
        return c.bill_line_id != null ? `b${c.bill_line_id}` : `e${c.transaction_line_id}`;
    },

    // What each waiting cost still has to bill once the form's own rows are
    // counted; only those with something left.
    jobCostsLeft() {
        const onForm = {};
        $$('#inv-lines tr').forEach(row => {
            for (const c of InvoicesPage.rowBilledCosts(row)) {
                const key = InvoicesPage.jobCostKey(c);
                onForm[key] = (onForm[key] || 0) + (parseFloat(c.amount) || 0);
            }
        });
        return (InvoicesPage._jobCosts || [])
            .map(c => ({ ...c, left: SalesLines.cents((parseFloat(c.unbilled) || 0) - (onForm[InvoicesPage.jobCostKey(c)] || 0)) }))
            .filter(c => c.left > 0);
    },

    // Ask the server what waits for this customer (and the header's job, if
    // one is chosen). What the invoice being edited already bills counts as
    // waiting: its rows on the form are taken off again in jobCostsLeft.
    async refreshJobCosts() {
        const form = $('#invoice-form');
        // no button, no asking (a page that draws the form without it)
        if (!form || !$('#inv-add-job-costs')) return;
        const seq = InvoicesPage._jobCostSeq = (InvoicesPage._jobCostSeq || 0) + 1;
        let costs = [], notes = {}, off = '';
        // a count that cannot be read leaves the button off, never the form
        try {
            const customerId = parseInt(form.customer_id.value);
            const currency = (form.currency ? form.currency.value : '').toUpperCase();
            const home = (InvoicesPage._jobCostSettings || {}).home || 'USD';
            if (customerId && currency && currency !== home) off = `Costs are billed on an invoice in ${home} only.`;
            if (customerId && !off) {
                let url = `/reports/unbilled-job-costs?customer_id=${customerId}`;
                const jobId = jobIdFromForm(form);
                if (jobId) url += `&job_id=${jobId}`;
                if (InvoicesPage._formInvoiceId) url += `&invoice_id=${InvoicesPage._formInvoiceId}`;
                const [data, said] = await Promise.all([
                    API.get(url),
                    API.get(`/reports/unbilled-job-costs/form-notes?customer_id=${customerId}${jobId ? `&job_id=${jobId}` : ''}`).catch(() => ({})),
                ]);
                notes = said || {};
                costs = ((data && data.jobs) || []).flatMap(j => j.costs || []);
            }
        } catch (e) { costs = []; }
        if (seq !== InvoicesPage._jobCostSeq) return; // a later choice answered first
        InvoicesPage._jobCosts = costs;
        InvoicesPage._jobCostNotes = { ...notes, off };
        InvoicesPage.closeJobCosts(false);
        InvoicesPage.showJobCostCount();
        // a new invoice for a job with costs waiting: the list is there to
        // look over, with the keyboard left where it is
        if (!InvoicesPage._formInvoiceId && (InvoicesPage._jobCostSettings || {}).autoOpen
            && jobIdFromForm(form) && InvoicesPage.jobCostsLeft().length) InvoicesPage.openJobCosts({ focus: false });
    },

    // The button opens the list; while it is open it goes to it, with what
    // is ticked and typed there kept
    jobCostButton() {
        if ($('#inv-job-costs') && !$('#inv-job-costs').hidden) $('#inv-job-costs-h')?.focus();
        else InvoicesPage.openJobCosts();
    },

    // Why no cost is waiting
    noCostsWhy() {
        const notes = InvoicesPage._jobCostNotes || {};
        const place = Terms.text(InvoicesPage.jobTerms() ? 'on this job' : "on this customer's jobs");
        const unmarked = Number(notes.not_billable) || 0;
        const tell = unmarked ? ` ${unmarked} ${unmarked === 1 ? 'cost' : 'costs'} ${place} ${unmarked === 1 ? 'is' : 'are'} not marked Billable. Tick Billable on the bill or expense line to bill it.` : '';
        if (notes.off) return notes.off;
        if ((InvoicesPage._jobCosts || []).length) return `Every billable cost ${place} is on this invoice.${tell}`;
        if (Number(notes.billed)) return `Every billable cost ${place} has been billed.${tell}`;
        return `No billable costs are waiting ${place}.${tell}`;
    },

    showJobCostCount() {
        const btn = $('#inv-add-job-costs');
        if (!btn) return;
        const n = InvoicesPage.jobCostsLeft().length;
        const terms = InvoicesPage.jobTerms();
        const mark = $('#inv-mark-cost-plus');
        if (mark) mark.hidden = !(terms && !terms.type && Terms.isConstruction());
        btn.textContent = `Billable costs (${n})`;
        // there once a customer is chosen, with none waiting too: it says why
        btn.hidden = !parseInt($('#invoice-form')?.customer_id.value);
        // (a cost-plus job's panel has its hours, with no cost waiting)
        if (n === 0 && !(terms && terms.costPlus)) InvoicesPage.closeJobCosts(false);
    },

    // ── Time and material (cost-plus jobs) ──────────────────────────────
    // On a cost-plus or GMP job the Job costs panel is Time and material:
    // hours typed in at a rate, above the job's costs waiting to be billed,
    // whose markup starts at the job's own fee.

    // The chosen job's terms, or null with no job chosen (or one the picker
    // doesn't list): {jobId, type, costPlus, feePct, feeAmount}
    jobTerms() {
        const sel = $('#invoice-form')?.job_id;
        const opt = sel && sel.value ? [...sel.options].find(o => o.value === sel.value) : null;
        if (!opt) return null;
        const d = opt.dataset;
        const num = (v) => (v ? parseFloat(v) : null);
        return {
            jobId: parseInt(opt.value), type: d.billsAs || '',
            costPlus: d.billsAs === 'cost_plus' || d.billsAs === 'gmp',
            feePct: num(d.feePct), feeAmount: num(d.feeAmount),
        };
    },

    // Say so on the job itself, where its Contract tab shows it and the jobs
    // under it follow.
    async markCostPlus() {
        const form = $('#invoice-form');
        const terms = InvoicesPage.jobTerms();
        if (!terms || terms.type) return;
        try {
            await API.put(`/jobs/${terms.jobId}/contract`, { contract_type: 'cost_plus' });
            const jobs = Object.fromEntries((await API.get('/jobs')).map(j => [String(j.id), j]));
            if (!form.isConnected) return;
            for (const opt of form.job_id.options) {
                const j = jobs[opt.value];
                if (!j || !j.bills_as) continue;
                opt.dataset.billsAs = j.bills_as;
                opt.dataset.feePct = j.bills_fee_pct ?? '';
                opt.dataset.feeAmount = j.bills_fee_amount ?? '';
            }
            // its costs are looked at again: they start ticked now
            await InvoicesPage.refreshJobCosts();
            $('#inv-add-job-costs')?.focus();
            toast(Terms.text("Job set to cost-plus. Its fee is on the job's Contract tab."));
        } catch (err) { toast(err.message, 'error'); }
    },

    // The item hours were last billed on, kept on this computer per company
    _timeItemKey() {
        let company = '';
        try { company = localStorage.getItem('slowbooks_company') || ''; } catch (e) { /* none */ }
        return `slowbooks_time_item:${company}`;
    },
    timeItem() {
        try { return localStorage.getItem(InvoicesPage._timeItemKey()) || ''; } catch (e) { return ''; }
    },

    // The hourly rates charged before, the last one first, kept on this
    // computer per company
    _billRatesKey() { return InvoicesPage._timeItemKey().replace('time_item', 'bill_rates'); },
    billRates() {
        try {
            const list = JSON.parse(localStorage.getItem(InvoicesPage._billRatesKey()) || '[]');
            return Array.isArray(list) ? list.map(String).filter(r => Number(r) > 0) : [];
        } catch (e) { return []; }
    },
    rememberBillRate(rate) {
        if (!(Number(rate) > 0)) return;
        const list = [String(Number(rate)), ...InvoicesPage.billRates().filter(r => Number(r) !== Number(rate))];
        try { localStorage.setItem(InvoicesPage._billRatesKey(), JSON.stringify(list.slice(0, 12))); } catch (e) { /* typed again next time */ }
    },
    billRate() {
        const v = $('#tm-bill-rate')?.value || '';
        return Number(v) > 0 ? v : '';
    },

    // A new hourly rate goes into every labor line and typed hour left
    // blank or still at the one before; a line's own rate stays.
    billRateChanged() {
        const rate = InvoicesPage.billRate();
        const before = InvoicesPage._billRate || '';
        for (const box of $$('#tm-rows .tm-rate, #jc-costs .jc-hourly')) {
            // (data-item-rate: the price of the line's item, filled in for it)
            if (box.value === '' || box.value === before || box.value === box.dataset.itemRate) box.value = rate || box.dataset.itemRate || '';
        }
        InvoicesPage._billRate = rate;
        InvoicesPage.jobCostProblem('');
        InvoicesPage.timeAmounts();
        InvoicesPage.chargeAmounts();
    },

    // A cost that is somebody's work, so it can be billed by the hour
    isLabor(cost) {
        return ['labor', 'subcontract'].includes(cost.cost_type)
            || /\b(sub-?contract|labor|labour)/i.test(cost.account_name || '');
    },

    // The hours or the quantity on the bill, 1 where a purchase gives none.
    // Work entered as 1 at LUMP_SUM or more is a price for the job, not an
    // hour's pay, so its hours are left to type; so are those of a cost part
    // billed.
    LUMP_SUM: 100,
    costHours(cost) {
        if (cost.left !== SalesLines.cents(cost.amount)) return '';
        const q = Number(cost.quantity) || 0;
        if (!InvoicesPage.isLabor(cost)) return String(q > 0 ? q : 1);
        return q > 0 && !(q === 1 && Number(cost.rate) >= InvoicesPage.LUMP_SUM) ? String(q) : '';
    },

    // What an hour of the work goes for: the rate charged last, or the
    // price of the item it is billed on
    hourlyHtml(cost, label) {
        const item = InvoicesPage.costItem(cost).item;
        const own = item && Number(item.rate) > 0 ? String(Number(item.rate)) : '';
        return `<input class="jc-rate jc-hourly money" type="number" step="any" data-item-rate="${escapeHtml(own)}" value="${escapeHtml(InvoicesPage.billRates()[0] || own)}" aria-label="Hourly rate for ${label}" style="width:80px">`;
    },

    // What a cost-plus invoice says a cost was, to put right before it goes
    // on. One that names no more than a kind of thing ("Miscellaneous
    // Material") is pointed at: the customer will ask what it was.
    costTextHtml(cost, label) {
        const text = InvoicesPage.costItem(cost).text.trim();
        const vague = !InvoicesPage.isLabor(cost) && (!text || /^(misc\b|miscellaneous|sundr(y|ies)|materials?$|supplies$|tools and small)/i.test(text));
        return `<input class="jc-text" value="${escapeHtml(text)}" title="${escapeHtml(cost.description || '')}" aria-label="Description for ${label}" style="width:100%; min-width:320px;">${vague
            ? '<div class="jc-vague" style="color:var(--text-danger); font-size:11px;">Say what was bought, so the customer doesn\'t have to ask.</div>' : ''}`;
    },

    // How the lines go on the invoice, as last ticked on this computer
    _tidy: [
        ['titles', 'Labor and Material titles', true],
        ['merge', 'Combine lines that match', true],
        ['round', 'Round material to whole dollars', false],
    ],
    _tidyKey(name) { return InvoicesPage._timeItemKey().replace('time_item', `tidy_${name}`); },
    tidyHtml() {
        return `<div role="group" aria-label="How the lines go on the invoice" style="display:flex; flex-wrap:wrap; gap:16px; margin-top:8px;">${InvoicesPage._tidy.map(([name, words, on]) => {
            let kept = null;
            try { kept = localStorage.getItem(InvoicesPage._tidyKey(name)); } catch (e) { /* as it comes */ }
            return `<label style="font-weight:normal;"><input type="checkbox" id="tidy-${name}" style="width:auto;" ${(kept === null ? on : kept === '1') ? 'checked' : ''}> ${words}</label>`;
        }).join('')}</div>`;
    },
    tidyChoices() {
        const out = {};
        for (const [name] of InvoicesPage._tidy) {
            const box = $(`#tidy-${name}`);
            out[name] = !!(box && box.checked);
            if (!box) continue;
            try { localStorage.setItem(InvoicesPage._tidyKey(name), box.checked ? '1' : '0'); } catch (e) { /* asked again */ }
        }
        return out;
    },

    // A quantity and a price each that come to exactly `total`; where no
    // price to 4 places does, one at the total.
    priced(quantity, total) {
        const each = Math.round(total / quantity * 10000) / 10000;
        return SalesLines.cents(quantity * each) === total ? { quantity, rate: each } : { quantity: 1, rate: total };
    },

    // The same work on the same item at the same rate, or the same thing
    // bought twice, as one line: hours and quantities added up, and every
    // cost it stands for still named on it, so each counts as billed.
    // `hourly` lines keep their rate; the others come to their costs.
    tidyLines(lines, { merge, round }) {
        const out = [];
        const words = (s) => s.replace(/\s+/g, ' ').trim();
        const byKey = {};
        for (const line of lines) {
            const key = JSON.stringify([line.item_id, line.job_id, line.cost_code_id, line.cost_type, line.hourly ? line.rate : null,
                line.hourly ? '' : words(line.description).toLowerCase()]);
            const same = merge && byKey[key];
            if (!same) {
                out.push(byKey[key] = { ...line, said: [words(line.description)] });
                continue;
            }
            same.quantity = Math.round((same.quantity + line.quantity) * 10000) / 10000;
            same.total = SalesLines.cents(same.total + line.total);
            same.billed_costs = [...same.billed_costs, ...line.billed_costs];
            if (!same.said.some(s => s.toLowerCase() === words(line.description).toLowerCase())) same.said.push(words(line.description));
        }
        for (const line of out) {
            line.description = line.said.join(', ');
            if (line.hourly) continue;
            // never rounded away to nothing
            const total = round && !line.labor && Math.round(line.total) > 0 ? Math.round(line.total) : line.total;
            Object.assign(line, InvoicesPage.priced(line.quantity, total));
        }
        return out;
    },

    // The title's row on the form: words, no item and no price
    titleRow(words) {
        return $$('#inv-lines tr').find(row => !ItemQuickAdd.itemId(row.querySelector('.line-item'))
            && (row.querySelector('.line-desc')?.value || '').trim().toUpperCase() === words
            && !(parseFloat(row.querySelector('.line-rate')?.value) || 0));
    },

    // Labor, then material, each by the item it is billed on and its date
    sortCosts(costs) {
        const name = (c) => { const i = InvoicesPage.costItem(c).item; return i ? (i.path_name || i.name) : ''; };
        return costs.map(c => ({ c, material: InvoicesPage.isLabor(c) ? 0 : 1, name: name(c) }))
            // no item yet goes last, by the picker that has to name one
            .sort((a, b) => a.material - b.material || !a.name - !b.name
                || a.name.localeCompare(b.name) || String(a.c.date).localeCompare(String(b.c.date)))
            .map(x => x.c);
    },

    // The heading over a job's labor or its material: a tick for all of it
    // and what the ticked ones come to
    costGroupHtml(kind, jobId, jobName) {
        const title = kind === 'labor' ? 'Labor' : 'Material';
        return `<tr class="jc-group" data-group-head="${kind}-${jobId}">
            <td style="text-align:center"><input type="checkbox" class="jc-group-pick" aria-label="Bill all ${title.toLowerCase()} for ${escapeHtml(jobName || '')}" checked onchange="InvoicesPage.tickCostGroup('${kind}-${jobId}', this.checked)"></td>
            <th scope="colgroup" colspan="11" style="text-align:left;">${title}</th>
            <td class="amount jc-group-total" style="font-weight:bold;"></td></tr>`;
    },
    tickCostGroup(group, on) {
        for (const box of $$(`#jc-costs tr[data-group="${group}"] .jc-pick`)) box.checked = on;
        InvoicesPage.chargeAmounts();
    },

    // What each ticked cost comes to for the customer, and all of them
    chargeAmounts() {
        const total = $('#jc-total');
        if (!total) return;
        const markup = Number($('#jc-markup').value) || 0;
        const groups = {};
        let sum = 0, unpriced = 0;
        for (const row of $$('#jc-costs tr[data-cost]')) {
            const rate = Number(row.querySelector('.jc-rate')?.value) || 0;
            const hours = Number(row.querySelector('.jc-hours')?.value) || 0;
            // (whole dollars, where ticked, are rounded as the lines go on)
            const charge = SalesLines.cents(rate > 0 ? hours * rate : (Number(row.querySelector('.jc-now').value) || 0) * (1 + markup / 100));
            row.querySelector('.jc-charge').textContent = formatCurrency(charge);
            const each = row.querySelector('.jc-rate:not(.jc-hourly)');
            if (each) each.placeholder = markup > 0 ? `cost + ${+markup.toFixed(2)}%` : 'at cost';
            const group = groups[row.dataset.group] = groups[row.dataset.group] || { sum: 0, all: true };
            if (!row.querySelector('.jc-pick').checked) { group.all = false; continue; }
            group.sum += charge;
            sum += charge;
            if (row.querySelector('.jc-hourly') && !(rate > 0)) unpriced++;
        }
        for (const head of $$('#jc-costs tr[data-group-head]')) {
            const group = groups[head.dataset.groupHead];
            head.querySelector('.jc-group-total').textContent = formatCurrency(SalesLines.cents(group.sum));
            head.querySelector('.jc-group-pick').checked = group.all;
        }
        const warn = $('#jc-unpriced');
        warn.hidden = !unpriced;
        warn.textContent = unpriced ? `${unpriced} labor ${unpriced === 1 ? 'line has' : 'lines have'} no rate, and would be billed at what you paid. Type Your hourly rate at the top, or a rate on the line.` : '';
        total.textContent = `Ticked costs come to ${formatCurrency(SalesLines.cents(sum))} for the customer`;
    },

    timeSectionHtml(itemOpts) {
        return `
            <div class="form-grid">
                <div class="form-group"><label for="tm-bill-rate">Your hourly rate</label>
                    <input type="number" class="money" id="tm-bill-rate" step="any" list="tm-rates" aria-describedby="tm-bill-rate-help" value="${escapeHtml(InvoicesPage.billRates()[0] || '')}" oninput="InvoicesPage.billRateChanged()">
                    <datalist id="tm-rates">${InvoicesPage.billRates().map(r => `<option value="${escapeHtml(r)}"></option>`).join('')}</datalist>
                    <div class="hint" id="tm-bill-rate-help">What you charge the customer per hour, not what you pay. Type any rate, or pick one you used before. It fills every labor line below, and each line can still have its own.</div></div>
            </div>
            <h4 style="margin:0 0 6px; font-size:13px;">Time</h4>
            <div class="form-grid">
                <div class="form-group"><label for="tm-item">Bill time on item</label>
                    <select id="tm-item" aria-describedby="tm-item-help" onchange="InvoicesPage.timeItemChosen()">${itemOpts}</select>
                    <div class="hint" id="tm-item-help">Only for hours you type here. Hours are billed at their rate, with no markup added.</div></div>
            </div>
            <table class="line-items-table" id="tm-table">
                <thead><tr>
                    <th scope="col" class="tm-date">Date</th><th scope="col">Work done</th><th scope="col" class="tm-num">Hours</th>
                    <th scope="col" class="tm-num">Rate</th><th scope="col" class="col-amount">Amount</th><th scope="col" class="col-actions"></th>
                </tr></thead>
                <tbody id="tm-rows"></tbody>
            </table>
            <button type="button" class="btn btn-sm btn-secondary" style="margin-top:6px;" onclick="InvoicesPage.addTimeRow(true)">+ Add Time</button>
            <h4 style="margin:16px 0 6px; font-size:13px;">Material and other job costs</h4>`;
    },

    // A new row starts on the row above's date and rate
    addTimeRow(focus) {
        const tbody = $('#tm-rows');
        if (!tbody) return;
        const last = tbody.lastElementChild;
        const date = last ? last.querySelector('.tm-day').value : todayISO();
        const rate = last ? last.querySelector('.tm-rate').value : (InvoicesPage.billRate() || InvoicesPage.timeItemRate());
        tbody.insertAdjacentHTML('beforeend', `<tr>
            <td><input type="date" class="tm-day" aria-label="Date worked" value="${escapeHtml(date)}"></td>
            <td><input class="tm-desc" aria-label="Work done" placeholder="Who, and what they did"></td>
            <td><input type="number" class="tm-hours" aria-label="Hours" step="any" oninput="InvoicesPage.timeAmounts()"></td>
            <td><input type="number" class="tm-rate money" aria-label="Hourly rate" step="any" value="${escapeHtml(String(rate))}" oninput="InvoicesPage.timeAmounts()"></td>
            <td class="col-amount tm-amount">$0.00</td>
            <td><button type="button" class="btn btn-sm btn-danger" aria-label="Remove time" onclick="InvoicesPage.removeTimeRow(this)">X</button></td>
        </tr>`);
        if (focus) tbody.lastElementChild.querySelector('.tm-desc').focus();
    },

    removeTimeRow(btn) {
        btn.closest('tr').remove();
        if (!$('#tm-rows').children.length) InvoicesPage.addTimeRow(false);
        $('#tm-rows').lastElementChild.querySelector('.tm-desc').focus();
    },

    timeItemRate() {
        const item = (InvoicesPage._items || []).find(i => String(i.id) === String($('#tm-item')?.value || ''));
        return item && Number(item.rate) > 0 ? String(Number(item.rate)) : '';
    },

    // The item's price goes into every rate left blank, or still at the
    // price of the item picked before; a rate typed by hand stays.
    timeItemChosen() {
        InvoicesPage.jobCostProblem('');
        if (InvoicesPage.billRate()) return;  // the hourly rate goes first
        const rate = InvoicesPage.timeItemRate();
        const before = InvoicesPage._timeRate || '';
        for (const box of $$('#tm-rows .tm-rate')) {
            if (box.value === '' || box.value === before) box.value = rate;
        }
        InvoicesPage._timeRate = rate;
        InvoicesPage.timeAmounts();
    },

    timeAmounts() {
        for (const row of $$('#tm-rows tr')) {
            const amount = (parseFloat(row.querySelector('.tm-hours').value) || 0) * (parseFloat(row.querySelector('.tm-rate').value) || 0);
            row.querySelector('.tm-amount').textContent = formatCurrency(SalesLines.cents(amount));
        }
    },

    // The rows somebody has put work or hours in; one left as it was drawn
    // is nothing.
    timeRows() {
        return $$('#tm-rows tr').filter(row => row.querySelector('.tm-hours').value !== '' || row.querySelector('.tm-desc').value.trim());
    },

    // The typed hours as invoice lines, or false with the problem said
    timeLines(taxable) {
        const rows = InvoicesPage.timeRows();
        if (!rows.length) return [];
        const itemId = $('#tm-item').value;
        const labor = typeof CostTypes !== 'undefined' && (CostTypes._list || []).some(t => t.code === 'labor');
        const lines = [];
        for (const row of rows) {
            const hours = row.querySelector('.tm-hours'), rate = row.querySelector('.tm-rate');
            if (!(Number(hours.value) > 0)) return InvoicesPage.jobCostProblem('Enter the hours worked, more than 0.', hours);
            if (!(Number(rate.value) > 0)) return InvoicesPage.jobCostProblem('Enter the hourly rate, more than 0.', rate);
            const day = row.querySelector('.tm-day').value;
            lines.push({
                item_id: itemId ? parseInt(itemId) : '',
                is_taxable: taxable(itemId),
                description: [day ? formatDate(day) : '', row.querySelector('.tm-desc').value.trim() || 'Labor'].filter(Boolean).join(': '),
                quantity: Number(hours.value),
                rate: Number(rate.value),
                job_id: InvoicesPage.jobTerms()?.jobId,
                cost_type: labor ? 'labor' : null,
            });
        }
        if (!itemId) return InvoicesPage.jobCostProblem('Pick the item to bill time on.', $('#tm-item'));
        try { localStorage.setItem(InvoicesPage._timeItemKey(), itemId); } catch (e) { /* asked again next time */ }
        return lines;
    },

    // The item a cost is billed on without asking: its bill line's own, or
    // the one its memo names. A line entered on an account keeps its item in
    // the memo only, "Customer:Job \u2014 Item:Subitem - what was done", so the
    // part after the dash is read against the item list: the whole item name,
    // the longest that fits, and none when two items share it. A stock item is
    // never one: at quantity 1 the line would sell it from stock.
    // {item, text}: the item or null, and the memo without the job and item.
    costItem(cost) {
        // a purchase entered from a receipt can carry its item and order
        // number at the end, "Topcoat (order 1-2) (QB item: PAINTS)": the
        // item is read, and neither is for the customer
        const tag = /\s*\(QB item:\s*(.*)\)\s*$/i.exec(cost.description || '');
        const text = (cost.description || '').slice(0, tag ? tag.index : undefined).replace(/\s*\(order [\w-]+\)/gi, '').trim();
        const usable = (InvoicesPage._items || []).filter(i => !i.is_discount && !i.track_inventory);
        const own = cost.item_id && usable.find(i => i.id === cost.item_id);
        const at = text.lastIndexOf(' \u2014 ');
        const rest = at < 0 ? '' : text.slice(at + 3).trim();
        // the list writes "Exterior \u203a Trim", a memo "Exterior:Trim"
        const spell = (name) => name.split(Outline.SEP).join(':').trim();
        const low = rest.toLowerCase();
        let found = [], length = 0;
        for (const i of usable) {
            const name = spell(i.path_name || i.name || '').toLowerCase();
            if (!name || name.length < length || !(low === name || low.startsWith(`${name} - `))) continue;
            found = name.length > length ? [i] : [...found, i];
            length = name.length;
        }
        const named = found.length === 1 ? found[0] : null;
        const tagged = tag ? usable.filter(i => spell(i.path_name || i.name || '').toLowerCase() === tag[1].trim().toLowerCase()) : [];
        const done = named ? rest.slice(length).replace(/^ - /, '').trim() : '';
        return { item: own || named || (tagged.length === 1 ? tagged[0] : null), text: named ? (done || rest) : text };
    },

    openJobCosts({ focus = true } = {}) {
        const panel = $('#inv-job-costs');
        const btn = $('#inv-add-job-costs');
        const costs = InvoicesPage.jobCostsLeft();
        const terms = InvoicesPage.jobTerms();
        const tm = !!(terms && terms.costPlus);
        if (!panel || (!costs.length && !tm && !parseInt($('#invoice-form')?.customer_id.value))) return;
        const cfg = InvoicesPage._jobCostSettings || {};
        // a cost-plus job's own fee is its markup; a fixed fee is billed by
        // itself and marks nothing up
        const markup = tm && terms.feeAmount != null ? '0' : tm && terms.feePct != null ? String(terms.feePct) : (cfg.markup || '0');
        // never a stock item: a cost line at quantity 1 would sell one from stock
        const items = (InvoicesPage._items || []).filter(i => !i.is_discount && !i.track_inventory);
        const itemOpts = (picked) => '<option value="">Select...</option>'
            + items.map(i => `<option value="${i.id}"${ItemQuickAdd.nest(i)} ${String(i.id) === String(picked || '') ? 'selected' : ''}>${escapeHtml(ItemQuickAdd.label(i))}</option>`).join('');
        const jobs = [...new Set(costs.map(c => c.job_id))];
        // Costs that may be in the price of an estimate or a contract already
        // start unticked, and the list says so
        const priced = (InvoicesPage._jobCostNotes || {}).priced || {};
        const why = { estimate: 'This job has an estimate', contract: 'This job has a contract price' };
        const warnHtml = (jobId) => !priced[jobId] ? '' : `<tr class="jc-priced"><td colspan="${tm ? 13 : 10}" style="color:var(--text-danger);">${escapeHtml(Terms.text(why[priced[jobId]] || why.estimate))}, so these costs start unticked. Tick only what is extra to that price.</td></tr>`;
        const rows = jobs.map(jobId => {
            const mine = tm ? InvoicesPage.sortCosts(costs.filter(c => c.job_id === jobId)) : costs.filter(c => c.job_id === jobId);
            return `<tr><th scope="colgroup" colspan="${tm ? 13 : 10}" style="text-align:left; background:var(--gray-50);">${escapeHtml(mine[0].job_name)}</th></tr>${warnHtml(jobId)}`
                + mine.map((c, n) => {
                    const kind = InvoicesPage.isLabor(c) ? 'labor' : 'material';
                    const first = tm && (!n || InvoicesPage.isLabor(mine[n - 1]) !== InvoicesPage.isLabor(c));
                    const key = InvoicesPage.jobCostKey(c);
                    const label = escapeHtml(c.label);
                    const on = InvoicesPage.costItem(c).item;
                    const doc = `${c.source === 'bill' ? 'Bill' : 'Expense'} ${c.number || ''}`.trim();
                    return `${first ? InvoicesPage.costGroupHtml(kind, jobId, c.job_name) : ''}<tr data-cost="${key}"${tm ? ` data-group="${kind}-${jobId}"` : ''}>
                        <td style="text-align:center"><input type="checkbox" class="jc-pick" aria-label="Bill ${label}"${priced[jobId] ? '' : ' checked'}></td>
                        <td>${escapeHtml(c.date)}</td>
                        <td>${escapeHtml(c.vendor_name || '')}</td>
                        <td>${escapeHtml(doc)}</td>
                        <td>${escapeHtml(c.account_name || '')}</td>
                        <td>${tm ? InvoicesPage.costTextHtml(c, label) : escapeHtml(c.description || '')}</td>
                        <td class="jc-on">${escapeHtml(on ? (on.path_name || on.name) : 'Item picked above')}</td>
                        <td class="amount">${formatCurrency(c.amount)}</td>
                        <td class="amount">${formatCurrency(SalesLines.cents(c.amount - c.left))}</td>
                        <td><input class="jc-now money" type="number" step="any" value="${c.left.toFixed(2)}" aria-label="Bill now for ${label}" style="width:100px"></td>
                        ${!tm ? '' : `<td><input class="jc-hours" type="number" step="any" value="${InvoicesPage.costHours(c)}" aria-label="${InvoicesPage.isLabor(c) ? 'Hours' : 'Quantity'} for ${label}" style="width:70px"></td>
                        <td>${InvoicesPage.isLabor(c)
        ? InvoicesPage.hourlyHtml(c, label)
        : `<input class="jc-rate money" type="number" step="any" placeholder="at cost" aria-label="Price each for ${label}" style="width:95px">`}</td>
                        <td class="amount jc-charge"></td>`}
                    </tr>`;
                }).join('');
        }).join('');
        const none = !costs.length;
        panel.innerHTML = `
            <h3 id="inv-job-costs-h" tabindex="-1" style="margin:0 0 8px; font-size:14px;">${escapeHtml(T('Job'))} costs to bill</h3>
            ${tm ? InvoicesPage.timeSectionHtml(itemOpts(InvoicesPage.timeItem())) : ''}
            ${none ? '<p class="hint" id="jc-none"></p>' : `
            ${tm ? '<p class="hint" style="margin:0 0 6px;">If a labor bill is ticked here, don\'t type the same hours above.</p>' : ''}
            <div class="form-grid">
                <div class="form-group"><label for="jc-markup">${tm ? 'Material markup %' : 'Markup %'}</label>
                    <input id="jc-markup" type="number" step="0.0001" min="0" max="999.9999" value="${escapeHtml(markup)}"${tm ? ' oninput="InvoicesPage.chargeAmounts()"' : ''}>${tm ? `
                    <div class="hint">Added to material, and to any line with no rate of yours. Set the one it starts with in Settings, Bill job costs.</div>` : ''}${tm && terms.feeAmount != null ? `
                    <div class="hint">This job has a fixed fee of ${formatCurrency(terms.feeAmount)}. Bill it on a line of its own.</div>` : ''}</div>
                <div class="form-group"><label for="jc-item">Bill on item</label>
                    <select id="jc-item" aria-describedby="jc-item-help" onchange="InvoicesPage.jobCostProblem('')">${itemOpts(cfg.item)}</select>
                    <div class="hint" id="jc-item-help">Only for costs with no item of their own. The list shows which those are.</div></div>
                <div class="form-group"><label style="font-weight:normal;"><input type="checkbox" id="jc-own-line" aria-describedby="jc-own-line-help" onchange="InvoicesPage.jobCostOwnLine()"> Markup on its own line</label>
                    <div class="hint" id="jc-own-line-help">${escapeHtml(Terms.text("Off, the markup is in each line's rate. On, the costs go on at cost and one markup line is added per job; that line is yours to change if a cost is taken off later."))}</div></div>
                <div class="form-group" id="jc-markup-item-group" hidden><label for="jc-markup-item">Item for markup</label>
                    <select id="jc-markup-item" onchange="InvoicesPage.jobCostProblem('')">${itemOpts(cfg.markupItem)}</select></div>
            </div>
            <div style="overflow-x:auto;"${tm ? ' oninput="InvoicesPage.chargeAmounts()" onchange="InvoicesPage.chargeAmounts()"' : ''}>
            <table class="line-items-table">
                <thead><tr>
                    <th scope="col"${tm ? ' class="jc-all"' : ''}>${tm ? '<label style="white-space:nowrap;"><input type="checkbox" id="jc-all" style="width:auto;"' + (jobs.some(j => priced[j]) ? '' : ' checked') + ' onchange="InvoicesPage.tickAllCosts(this.checked)"> All</label>' : 'Bill'}</th><th scope="col">Date</th><th scope="col">Vendor</th><th scope="col">Document</th><th scope="col">Account</th><th scope="col">${tm ? 'Description on the invoice' : 'Memo'}</th><th scope="col">Billed on item</th>
                    <th scope="col" class="col-amount">Cost</th><th scope="col" class="col-amount">Billed</th><th scope="col" class="col-amount">${tm ? 'Cost to bill' : 'Bill now'}</th>${tm ? '<th scope="col">Hours or qty</th><th scope="col">Your rate</th><th scope="col" class="col-amount">Charge</th>' : ''}
                </tr></thead>
                <tbody id="jc-costs">${rows}</tbody>
            </table>
            </div>
            ${tm ? '<p id="jc-total" style="margin:6px 0 0; text-align:right; font-weight:bold;"></p><p id="jc-unpriced" role="status" style="margin:2px 0 0; text-align:right; color:var(--text-danger);" hidden></p>' : ''}`}
            ${tm ? InvoicesPage.tidyHtml() : ''}
            <p id="jc-problem" role="alert" style="color:var(--text-danger); margin:6px 0 0 0;"></p>
            <div style="display:flex; gap:6px; margin-top:8px;">
                ${none && !tm ? '' : `<button type="button" class="btn btn-sm btn-primary" id="jc-add" onclick="InvoicesPage.addJobCosts()">${tm ? 'Add to invoice' : 'Add selected costs'}</button>`}
                <button type="button" class="btn btn-sm btn-secondary" onclick="InvoicesPage.closeJobCosts(true)">${none && !tm ? 'Close' : 'Cancel'}</button>
            </div>`;
        if (none) $('#jc-none').textContent = InvoicesPage.noCostsWhy();
        panel.hidden = false;
        InvoicesPage._timeRate = tm ? InvoicesPage.timeItemRate() : '';
        if (tm) {
            $('#inv-job-costs-h').textContent = 'Time and material to bill';
            InvoicesPage._billRate = InvoicesPage.billRate();
            InvoicesPage.addTimeRow(false);
            InvoicesPage.chargeAmounts();
        }
        if (btn) btn.setAttribute('aria-expanded', 'true');
        if (focus) $('#inv-job-costs-h').focus();
    },

    tickAllCosts(on) {
        for (const box of $$('#jc-costs .jc-pick')) box.checked = on;
        InvoicesPage.chargeAmounts();
    },

    jobCostOwnLine() {
        const group = $('#jc-markup-item-group');
        if (group) group.hidden = !$('#jc-own-line').checked;
    },

    closeJobCosts(refocus) {
        const panel = $('#inv-job-costs');
        const btn = $('#inv-add-job-costs');
        if (!panel || panel.hidden) return;
        panel.hidden = true;
        panel.innerHTML = '';
        if (btn) {
            btn.setAttribute('aria-expanded', 'false');
            if (refocus && !btn.hidden) btn.focus();
        }
    },

    // A sentence in the panel, said to a screen reader, with the keyboard
    // put on the field it is about.
    jobCostProblem(text, field) {
        const p = $('#jc-problem');
        if (p) p.textContent = text;
        if (field) field.focus();
        return false;
    },

    addJobCosts() {
        const costs = InvoicesPage.jobCostsLeft();
        const byKey = Object.fromEntries(costs.map(c => [InvoicesPage.jobCostKey(c), c]));
        // no cost waiting on a cost-plus job: the panel has its hours alone
        const some = !!$('#jc-costs');
        const markupField = $('#jc-markup');
        const markup = !some || markupField.value.trim() === '' ? 0 : Number(markupField.value);
        if (!(markup >= 0 && markup <= 999.9999)) {
            return InvoicesPage.jobCostProblem('Markup % is a number from 0 to 999.9999.', markupField);
        }
        const ownLine = some && $('#jc-own-line').checked && markup > 0;
        const item = some ? $('#jc-item').value : '';
        const markupItem = some ? $('#jc-markup-item').value : '';
        const tm = !!$('#tm-rows');
        const picked = [];
        for (const row of $$('#jc-costs tr[data-cost]')) {
            if (!row.querySelector('.jc-pick').checked) continue;
            const cost = byKey[row.dataset.cost];
            const field = row.querySelector('.jc-now');
            const now = SalesLines.cents(Number(field.value));
            if (!(now > 0) || now !== Number(field.value)) {
                return InvoicesPage.jobCostProblem(`Bill now for ${cost.label} is an amount in dollars and cents, more than 0.`, field);
            }
            if (now > cost.left) {
                return InvoicesPage.jobCostProblem(`${cost.label} has ${formatCurrency(cost.left)} left to bill.`, field);
            }
            const on = InvoicesPage.costItem(cost);
            if (!on.item && !item) {
                return InvoicesPage.jobCostProblem(`Pick an item under Bill on item: ${cost.label} has none of its own.`, $('#jc-item'));
            }
            // by the hour at the rate charged, or at cost with the markup
            const rateBox = row.querySelector('.jc-rate');
            const rate = Number(rateBox?.value) || 0;
            const hoursBox = row.querySelector('.jc-hours');
            const hours = Number(hoursBox?.value) || 0;
            if (rateBox && (rate < 0 || hours < 0)) {
                return InvoicesPage.jobCostProblem(`${cost.label}: hours and rate can't be less than 0.`, rate < 0 ? rateBox : hoursBox);
            }
            if (rate > 0 && !hours) {
                return InvoicesPage.jobCostProblem(`Enter the ${InvoicesPage.isLabor(cost) ? 'hours' : 'quantity'} for ${cost.label}, or clear its rate to bill it at cost.`, hoursBox);
            }
            picked.push({ cost, now, on, hours, rate, text: (row.querySelector('.jc-text')?.value || '').trim() });
        }
        const timed = InvoicesPage.timeRows().length > 0;
        if (!picked.length && !timed) {
            if ($('#tm-rows')) return InvoicesPage.jobCostProblem(some ? 'Enter some hours, or tick a cost to bill.' : 'Enter some hours to bill.', $('#tm-rows .tm-hours'));
            return InvoicesPage.jobCostProblem('Tick at least one cost to bill.', $('#jc-costs .jc-pick'));
        }
        if (ownLine && picked.some(p => !p.rate) && !markupItem) {
            return InvoicesPage.jobCostProblem('Pick the item the markup line goes on.', $('#jc-markup-item'));
        }
        const byId = Object.fromEntries((InvoicesPage._items || []).map(i => [String(i.id), i]));
        // The Tax box follows the line's item, as it does when the item is
        // picked by hand (SalesLines.fillFromItem); an exempt customer's is
        // held off by TaxExempt.enforce in recalc.
        const taxable = (id) => !byId[String(id)] || byId[String(id)].is_taxable !== false;
        let lines = picked.map(({ cost, now, on, hours, rate, text }) => {
            const doc = `${cost.source === 'bill' ? 'Bill' : 'Expense'} ${cost.number || ''}`.trim();
            const what = [cost.vendor_name, doc].filter(Boolean).join(', ');
            const itemId = on.item ? on.item.id : parseInt(item);
            const labor = tm && InvoicesPage.isLabor(cost);
            const total = ownLine ? now : SalesLines.cents(now * (1 + markup / 100));
            return {
                // for tidyLines: who was paid stays off a cost-plus invoice
                labor, hourly: tm && rate > 0, total: rate ? SalesLines.cents(hours * rate) : total,
                item_id: itemId,
                is_taxable: taxable(itemId),
                description: tm ? (text || (labor ? 'Labor' : 'Material')) : (on.text ? `${what}: ${on.text}` : what),
                quantity: tm && (rate || now === cost.left) ? (hours || 1) : 1,
                rate: rate || total,
                job_id: cost.job_id,
                cost_code_id: cost.cost_code_id,
                cost_type: cost.cost_type,
                billed_costs: [{
                    bill_line_id: cost.bill_line_id,
                    transaction_line_id: cost.transaction_line_id,
                    amount: now.toFixed(2),
                    markup_pct: rate ? 0 : markup,
                }],
            };
        });
        const tidy = InvoicesPage.tidyChoices();
        if (tm) lines = InvoicesPage.tidyLines(lines, tidy);
        if (ownLine) {
            // one markup line per job, after that job's costs
            const marked = picked.filter(p => !p.rate);
            for (const jobId of [...new Set(marked.map(p => p.cost.job_id))]) {
                const atCost = marked.filter(p => p.cost.job_id === jobId).reduce((sum, p) => sum + p.now, 0);
                lines.push({
                    item_id: parseInt(markupItem),
                    is_taxable: taxable(markupItem),
                    description: Terms.text(`Markup ${+markup.toFixed(4)}% on job costs`),
                    quantity: 1,
                    rate: SalesLines.cents(atCost * markup / 100),
                    job_id: jobId,
                });
            }
        }
        const hours = InvoicesPage.timeLines(taxable);
        if (!hours) return false;
        hours.forEach(line => { line.labor = true; });
        lines.unshift(...hours);
        if (tm) lines = [...lines.filter(l => l.labor), ...lines.filter(l => !l.labor)];
        InvoicesPage.rememberBillRate(InvoicesPage.billRate());
        const tbody = $('#inv-lines');
        // the empty line a new invoice starts with gives way to the costs
        for (const row of $$('#inv-lines tr')) {
            const empty = !ItemQuickAdd.itemId(row.querySelector('.line-item'))
                && !(row.querySelector('.line-desc')?.value || '').trim()
                && !(parseFloat(row.querySelector('.line-rate')?.value) || 0);
            if (empty) row.remove();
        }
        let first = null;
        const put = (line, before) => {
            const idx = InvoicesPage.lineCount++;
            const html = InvoicesPage.lineRowHtml(idx, line, InvoicesPage._items);
            if (before) before.insertAdjacentHTML('beforebegin', html);
            else tbody.insertAdjacentHTML('beforeend', html);
            return before ? before.previousElementSibling : tbody.lastElementChild;
        };
        for (const line of lines) {
            // labor goes above a Material title already there
            const below = tm && line.labor ? InvoicesPage.titleRow('MATERIAL') : null;
            const title = line.labor ? 'LABOR' : 'MATERIAL';
            if (tidy.titles && !InvoicesPage.titleRow(title)) put({ description: title, quantity: 1, rate: 0, is_taxable: false }, below);
            const row = put(line, below);
            first = first || row;
        }
        InvoicesPage.recalc();
        InvoicesPage.closeJobCosts(false);
        InvoicesPage.showJobCostCount();
        // the keyboard goes to the first line added
        first?.querySelector('.line-desc')?.focus();
        return true;
    },

    itemSelected(idx) {
        const row = $(`[data-line="${idx}"]`);
        // "+ Add item" opens the quick add; its save picks the item here (#445)
        if (row && ItemQuickAdd.selected(row.querySelector('.line-item'), InvoicesPage._items, () => InvoicesPage.itemSelected(idx))) return;
        if (row) SalesLines.showOnHand(row, InvoicesPage._items);
        if (row && SalesLines.fillFromItem(row, InvoicesPage._items)) InvoicesPage.recalc();
    },

    recalc() {
        TaxExempt.enforce(InvoicesPage._customers, $('#inv-customer-select')?.value, $('#inv-lines'), $('#invoice-form'));
        // the cost code and type show while a job is chosen (#1055)
        if (InvoicesPage.costCells()) SalesCost.sync($('#invoice-form'), $('#inv-lines'));
        const cur = $('#invoice-form [name="currency"]')?.value;
        const rate = $('#invoice-form [name="tax_rate"]')?.value;
        const t = SalesLines.totals($('#inv-lines'), rate, cur);
        const kept = InvoicesPage._keptTax;
        const taxable = $$('#inv-lines tr').some(row => row.querySelector('.line-taxable')?.checked !== false);
        const keeping = kept != null && !(parseFloat(rate) > 0) && taxable;
        if (keeping) {
            t.tax = kept;
            t.total = SalesLines.cents(t.subtotal + kept);
        }
        const hint = document.getElementById('inv-kept-tax');
        if (hint) hint.style.display = keeping ? '' : 'none';
        SalesLines.show(t, ['inv-subtotal', 'inv-tax', 'inv-total'], cur);
        return t;
    },

    // Auto-fill due_date from date + terms when either changes, by the
    // server's one terms parser (#664): the terms list's rule, the discount
    // the terms offer, or a sentence when the terms aren't understood. The
    // save makes the same date when due_date arrives null. A due date the
    // person typed stays theirs until cleared or reset (#1496, the bill
    // form's rule too); `opening` when the form has just been drawn.
    async _recomputeDueDate(opening = false) {
        // Scope to the invoice form — a backced report page or another modal
        // could also have a [name="date"] input, and a bare document-level
        // query would grab whichever appears first in the DOM.
        const form = $('#invoice-form');
        if (!form) return;
        const dateEl = form.querySelector('[name="date"]');
        const termsEl = form.querySelector('[name="terms"]');
        const dueDateEl = form.querySelector('[name="due_date"]');
        if (!dateEl || !termsEl || !dueDateEl || !dateEl.value) return;
        const d = await PaymentTerms.followDue(dueDateEl, dateEl.value, termsEl.value, 'invoice', InvoicesPage._formInvoiceId, opening);
        if (!d) return;
        const hint = $('#invoice-terms-hint');
        if (hint) hint.innerHTML = PaymentTerms.hintHtml(d);
    },

    billToPayload(form, id) {
        const sent = typeof BillTo === 'undefined' ? {} : BillTo.payload(form);
        // a new one: the boxes are the whole address, a cleared line included
        return id || !Object.keys(sent).length ? sent : { ...sent, bill_to_as_sent: true };
    },

    async save(e, id) {
        e.preventDefault();
        const form = e.target;
        // Save & New (#1316): a new invoice only
        const andNew = !id && typeof SaveAndNew !== 'undefined' && SaveAndNew.asked(e);
        if (id && InvoicesPage._payAppInvoice) {
            try {
                // Notes and No online payment only: nothing reposts, so no
                // closed-period question here.
                await API.put('/invoices/' + id, {
                    notes: form.notes.value || null,
                    no_online_payment: form.no_online_payment ? form.no_online_payment.checked : false,
                });
                toastPosted(InvoicesPage.savedToast(true, form));
                App.refresh();
            } catch (err) { toast(err.message, 'error'); }
            return;
        }
        // costs ticked in the open list and not added yet would be left off
        if (!$('#inv-job-costs')?.hidden && $('#jc-costs .jc-pick:checked')) {
            InvoicesPage.jobCostProblem('The ticked costs are not on the invoice yet. Add them, or press Cancel to leave them for later.', $('#jc-add'));
            return;
        }
        // hours typed in the panel and not added yet would be left off
        if (InvoicesPage.timeRows().length) {
            InvoicesPage.jobCostProblem('These hours are not on the invoice yet. Press Add to invoice, or Cancel to leave them off.', $('#jc-add'));
            return;
        }
        const lines = [];
        $$('#inv-lines tr').forEach((row, i) => {
            lines.push({
                item_id: ItemQuickAdd.itemId(row.querySelector('.line-item')),
                description: row.querySelector('.line-desc')?.value || '',
                quantity: parseFloat(row.querySelector('.line-qty')?.value) || 1,
                is_taxable: row.querySelector('.line-taxable') ? row.querySelector('.line-taxable').checked : null,
                rate: parseFloat(row.querySelector('.line-rate')?.value) || 0,
                // a stored line job of another customer is dropped, so the
                // save clears it (the server refuses one it is asked to keep)
                job_id: JobPicker.ownJob(form, row.dataset.jobId ? parseInt(row.dataset.jobId) : null),
                class_id: InvoicesPage.lineClassFromRow(row),
                ...InvoicesPage.lineCostFromRow(row, form),
                line_order: i,
                // the job costs the line bills (#1206); always sent, so a
                // line without them says it bills none
                billed_costs: InvoicesPage.rowBilledCosts(row),
            });
        });

        // the terms text, and the id of the list entry when one is picked, so
        // a list pick whose name matches legacy text ties the document (#665)
        const termSel = PaymentTerms.selection(form.terms);
        const data = {
            customer_id: parseInt(form.customer_id.value),
            date: form.date.value,
            due_date: form.due_date.value || null,
            terms: termSel.terms,
            payment_term_id: termSel.payment_term_id,
            po_number: form.po_number.value || null,
            ...(typeof ContactsPanel === 'undefined' ? {} : ContactsPanel.contactPayload(form)),
            ...(typeof DocNumber === 'undefined' || id ? {} : DocNumber.payload(form, 'invoice_number')),
            ...InvoicesPage.billToPayload(form, id),
            is_pledge: form.is_pledge ? form.is_pledge.checked : false,
            no_online_payment: form.no_online_payment ? form.no_online_payment.checked : false,
            class_id: classIdFromForm(form),
            job_id: jobIdFromForm(form),
            tax_exempt: TaxExempt.value(form),
            ...currencyPayloadFromForm(form),
            tax_rate: (parseFloat(form.tax_rate.value) || 0) / 100,
            notes: form.notes.value || null,
            lines,
        };

        // no lines, or lines that add up to $0.00: asked first (ZeroTotal)
        // a nonprofit's question names the document by its pledge box
        const zero = Terms.isNonprofit()
            ? ZeroTotal.ask(InvoicesPage.docLabel({ is_pledge: InvoicesPage.formPledge(form) }), InvoicesPage.recalc().total, true)
            : ZeroTotal.ask(T('Invoice'), InvoicesPage.recalc().total);
        if (!zero) return;
        if (!(await TxnWarn.ok(form, { editing: !!id }))) return;
        if (!(await ClassWarn.ok(form, { rows: '#inv-lines tr', cls: 'line-class' }))) return;
        // Past the customer's credit limit? Say so, and let the user decide.
        const total = InvoicesPage.recalc().total;
        const before = InvoicesPage._editing;
        if (!before || total > before.total) {
            const customer = InvoicesPage._customers.find(c => c.id == data.customer_id);
            const owed = (total - (before ? before.paid : 0)) * (data.exchange_rate || 1);
            if (!(await InvoicesPage.creditLimitOk(customer, owed, id, InvoicesPage.noun(InvoicesPage.formPledge(form))))) return;
        }

        try {
            const saved = await SalesLines.sendAllowingZero(flags => {
                const body = { ...data, ...flags };
                // a new invoice carries the files attached before its first save (#881)
                if (!id) body.pending_attachments = PendingFiles.ids();
                return id ? API.put(`/invoices/${id}`, body) : API.post('/invoices', body);
            }, { ...zero, ...(InvoicesPage._overLimitOk ? { allow_over_credit_limit: true } : {}) });
            if (!saved) return; // $0.00 and the user said no: the form stays open
            if (!id) PendingFiles.saved();
            toastPosted(InvoicesPage.savedToast(!!id, form));
            // a stock item sold past what is on hand (#642): posted, and said
            for (const w of (saved && saved.warnings) || []) toast(w, 'warning');
            // the next invoice starts on this one's date (#1316)
            if (andNew) {
                await SaveAndNew.next(() => {
                    InvoicesPage._startDate = data.date || null;
                    return InvoicesPage.showForm();
                });
            }
            else App.refresh();
        } catch (err) { toast(err.message, 'error'); }
    },

    // The customer's credit limit, as a warning the user can pass: an invoice
    // that takes them past it asks first. A $512.13 invoice went to a
    // customer with a $500 limit without a word (2.17.3 exploratory, S-b).
    // What they owe is their open invoices' balances in home dollars, the
    // invoice being edited left out (its new amount is `owed`). Returns true
    // to go ahead; a failure to look is not a reason to stop.
    // `noun` is the document's word in the question (the invoice form's
    // follows its pledge box); left out, the dictionary's.
    async creditLimitOk(customer, owed, editingId = null, noun = null) {
        // set when the user said "save anyway", so the save carries
        // allow_over_credit_limit and the server (which asks too, #256)
        // doesn't ask twice
        InvoicesPage._overLimitOk = false;
        const limit = parseFloat(customer && customer.credit_limit);
        if (!customer || !(limit > 0)) return true;
        let open = 0;
        try {
            const invoices = await fetchAllPages(`/invoices?customer_id=${encodeURIComponent(customer.id)}&open_only=true`);
            invoices.forEach(i => {
                if (i.status === 'void' || (editingId && String(i.id) === String(editingId))) return;
                open += (parseFloat(i.balance_due) || 0) * (parseFloat(i.exchange_rate) || 1);
            });
        } catch (e) { return true; }
        const after = SalesLines.cents(open + (Number(owed) || 0));
        if (after <= limit) return true;
        InvoicesPage._overLimitOk = confirm(`${customer.name}'s credit limit is ${formatCurrency(limit)}. `
            + `With this ${noun || T('invoice')} they would owe ${formatCurrency(after)}. Save it anyway?`);
        return InvoicesPage._overLimitOk;
    },

    // The purchase orders that fill this invoice (#986): one invoice, many
    // POs, each a plain reference (nothing posts, no total changes). Each
    // opens its PO; × unlinks it; Create PO opens a new order with this
    // invoice set, linked on save; Link a PO… offers the open orders that
    // fill no invoice yet. The controls that change a link carry data-write,
    // so a read-only or accountant sign-in sees the list and nothing more.
    // A void invoice keeps its links and takes no new one. With Purchase
    // Orders turned off (Settings → Company → Features, #1636) the section
    // is not drawn: the links stay on the invoice and show again when the
    // area is turned back on.
    linkedPOsPanelHtml(inv) {
        if (inv.is_sales_receipt || !featureOn('purchase_orders')) return '';
        const id = Number(inv.id);
        const pos = inv.linked_purchase_orders || [];
        const rows = pos.map(p => `<tr>
                <td><a href="#" onclick="PurchaseOrdersPage.view(${Number(p.id)}); return false;">${escapeHtml(p.po_number)}</a></td>
                <td>${escapeHtml(p.vendor_name || '')}</td>
                <td>${PurchaseOrdersPage.statusBadge(p.status)}</td>
                <td class="amount">${formatCurrency(p.total)}</td>
                <td><button type="button" data-write class="btn btn-sm btn-danger" aria-label="Unlink purchase order ${escapeHtml(p.po_number)}" title="Unlink" onclick="InvoicesPage.unlinkPO(${id}, ${Number(p.id)})" style="padding:0 4px; font-size:10px;">×</button></td>
            </tr>`).join('');
        const list = pos.length
            ? `<div class="table-container"><table>
                    <thead><tr><th scope="col">PO</th><th scope="col">Vendor</th><th scope="col">Status</th><th scope="col" class="amount">Total</th><th scope="col"><span class="visually-hidden">Unlink</span></th></tr></thead>
                    <tbody>${rows}</tbody>
                </table></div>`
            : `<div style="margin-bottom:8px; font-size:11px; color:var(--text-muted);">No purchase orders fill this ${InvoicesPage.viewWord(inv)}.</div>`;
        const actions = inv.status === 'void' ? '' : `
                <div style="display:flex; flex-wrap:wrap; align-items:center; gap:4px; margin-top:6px;">
                    <button type="button" data-write class="btn btn-sm btn-secondary" onclick="InvoicesPage.createLinkedPO(${id})">Create PO</button>
                    <button type="button" data-write class="btn btn-sm btn-secondary" onclick="InvoicesPage.linkPOPicker(${id})">Link a PO…</button>
                    <span id="inv-po-picker"></span>
                </div>`;
        return `
            <div id="inv-po-links" style="margin-top:16px; border-top:1px solid var(--gray-200); padding-top:12px;">
                <h3 style="font-size:13px; margin-bottom:8px;">Linked purchase orders</h3>
                ${list}${actions}
            </div>`;
    },

    // The orders Link a PO… offers: open (not closed) and filling no
    // invoice yet, by number.
    linkablePOs(pos) {
        return (pos || [])
            .filter(p => !p.invoice_id && p.status !== 'closed')
            .sort((a, b) => String(a.po_number).localeCompare(String(b.po_number), undefined, { numeric: true }));
    },

    async linkPOPicker(invId) {
        const el = $('#inv-po-picker');
        if (!el) return;
        let pos;
        try { pos = await API.get('/purchase-orders'); } catch (err) { toast(err.message, 'error'); return; }
        const open = InvoicesPage.linkablePOs(pos);
        if (!open.length) {
            el.innerHTML = '<span style="font-size:11px; color:var(--text-muted);">No open purchase orders to link.</span>';
            return;
        }
        el.innerHTML = `<select id="inv-po-pick" data-write aria-label="Purchase order to link">${open.map(p =>
            `<option value="${Number(p.id)}">${escapeHtml(p.po_number)} · ${escapeHtml(p.vendor_name || '')} · ${formatCurrency(p.total)}</option>`).join('')}</select>
            <button type="button" data-write class="btn btn-sm btn-primary" onclick="InvoicesPage.linkPO(${Number(invId)})">Link</button>`;
    },

    async linkPO(invId, poId = null) {
        const pick = poId || parseInt($('#inv-po-pick')?.value);
        if (!pick) return;
        try {
            await API.post(`/invoices/${invId}/purchase-orders/${pick}`, {});
            toast('Purchase order linked');
            InvoicesPage.view(invId);
        } catch (err) { toast(err.message, 'error'); }
    },

    async unlinkPO(invId, poId) {
        try {
            await API.del(`/invoices/${invId}/purchase-orders/${poId}`);
            toast('Purchase order unlinked');
            InvoicesPage.view(invId);
        } catch (err) { toast(err.message, 'error'); }
    },

    // Create PO: a new purchase order with this invoice set, linked when it
    // is saved; the save comes back to the invoice.
    createLinkedPO(invId) {
        return PurchaseOrdersPage.showForm(null, { invoice_id: Number(invId) });
    },

    // A saved document's Attachments panel: an invoice's, and (#881) a
    // sales receipt's (its invoice), an estimate's, a purchase order's and a
    // vendor credit's, each under its own record type. The view calls
    // loadAttachments(entityType, id) once it is open.
    attachmentsPanelHtml(entityType, entityId) {
        const id = Number(entityId);
        const type = escapeHtml(entityType);
        return `
            <div style="margin-top:16px; border-top:1px solid var(--gray-200); padding-top:12px;">
                <h3 style="font-size:13px; margin-bottom:8px;">Attachments</h3>
                <div id="inv-attachments-list" style="margin-bottom:8px; font-size:11px;">Loading...</div>
                <input type="file" id="inv-attach-file" aria-label="File to attach" style="font-size:11px;">
                <button class="btn btn-sm btn-secondary" onclick="InvoicesPage.uploadAttachment(${id}, '${type}')" style="margin-left:4px;">Upload</button>
            </div>`;
    },

    async loadAttachments(entityType, entityId) {
        const el = $('#inv-attachments-list');
        if (!el) return;
        try {
            const attachments = await API.get(`/attachments/${entityType}/${entityId}`);
            if (attachments.length === 0) {
                el.innerHTML = '<span style="color:var(--text-muted);">No attachments</span>';
            } else {
                el.innerHTML = attachments.map(a =>
                    `<div style="display:flex; flex-wrap:wrap; align-items:center; gap:0 8px; padding:2px 0;">
                        ${a.missing ? `<span>${escapeHtml(a.filename)}</span>` : `<a href="/api/attachments/download/${a.id}" target="_blank">${escapeHtml(a.filename)}</a>`}
                        ${a.file_size == null ? '' : `<span style="color:var(--gray-400);">(${formatFileSize(a.file_size)})</span>`}
                        <button data-destructive aria-label="Delete attachment" class="btn btn-sm btn-danger" onclick="InvoicesPage.deleteAttachment(${a.id},'${entityType}',${entityId})" style="padding:0 4px; font-size:10px;">X</button>
                        ${storedFileNote(a)}
                    </div>`
                ).join('');
            }
        } catch (e) { el.innerHTML = ''; }
    },

    async uploadAttachment(entityId, entityType = 'invoice') {
        const fileInput = $('#inv-attach-file');
        if (!fileInput?.files[0]) { toast('Select a file first', 'error'); return; }
        const formData = new FormData();
        formData.append('file', fileInput.files[0]);
        try {
            const resp = await fetch(`/api/attachments/${encodeURIComponent(entityType)}/${entityId}`, { method: 'POST', body: formData });
            if (!resp.ok) throw new Error(await API.responseError(resp, 'Upload failed'));
            toast('Attachment uploaded');
            fileInput.value = '';
            InvoicesPage.loadAttachments(entityType, entityId);
        } catch (err) { toast(err.message, 'error'); }
    },

    async deleteAttachment(attachId, entityType, entityId) {
        if (!confirm('Delete this attachment?')) return;
        try {
            await API.del(`/attachments/${attachId}`);
            toast('Attachment deleted');
            InvoicesPage.loadAttachments(entityType, entityId);
        } catch (err) { toast(err.message, 'error'); }
    },
};

// Top-level const creates no window property — the topbar's
// data-action dispatch (bootstrap.js callByPath) needs this export.
window.InvoicesPage = InvoicesPage;
