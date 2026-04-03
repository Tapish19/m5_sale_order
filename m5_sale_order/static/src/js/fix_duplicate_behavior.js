odoo.define('m5_sale_order.fix_duplicate_behavior', function (require) {
    "use strict";
    const FormController = require('web.FormController');
    const core = require('web.core');
    const _t = core._t;

    FormController.include({

        /**
         * Override default duplicate logic to preserve computed/transient fields
         */
        _onDuplicateRecord: function () {
            // Gate: Only apply for Sale Order Line (or specific context flag)
            const rec = this.model.get(this.handle, {raw: true});
            const ctx = rec && rec.getContext ? rec.getContext() : {};
            const isTarget = (this.modelName === 'sale.order.line') || ctx.fix_duplicate_behavior;

            if (!isTarget) {
                // fallback to original behavior
                return this._super.apply(this, arguments);
            }
            const self = this;
            const record = this.model.get(this.handle, {raw: true});
            const fields = record.fields;
            const snapshot = {};

            // Step 1: capture safe fields from current record
            _.each(record.data, function (v, k) {
                const f = fields[k];
                if (!f) return;
                if (['one2many', 'many2many'].includes(f.type)) return;
                if (/^(id|res_id|display_name|__last_update|qty_|price_|margin_|total_|extended_)/.test(k)) return;
                snapshot[k] = v;
            });

            // Step 2: call original duplicate logic
            this.model.duplicateRecord(this.handle)
                .then(function (newHandle) {
                    self.handle = newHandle;
                    self._updateEnv();
                    self._setMode('edit');

                    try {
                        self.model.notifyChanges(self.handle, snapshot, {reload: false});
                    } catch (err) {
                        console.warn("EOXS: duplicate patch skipped (record not ready)", err);
                    }

                });
        },
    });
});
