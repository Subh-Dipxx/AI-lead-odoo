/** @odoo-module **/

import { FormController } from "@web/views/form/form_controller";
import { formView } from "@web/views/form/form_view";
import { registry } from "@web/core/registry";
import { onMounted, onPatched, onWillUnmount } from "@odoo/owl";

export class ScrapeJobFormController extends FormController {
    setup() {
        super.setup();
        this.pollInterval = null;

        onMounted(() => {
            this.checkAndStartPolling();
        });

        onPatched(() => {
            this.checkAndStartPolling();
        });

        onWillUnmount(() => {
            this.stopPolling();
        });
    }

    async afterExecuteActionButton(clickParams) {
        await super.afterExecuteActionButton(clickParams);
        if (clickParams && (clickParams.name === "action_start" || clickParams.name === "action_resume")) {
            this.checkAndStartPolling();
        }
    }

    checkAndStartPolling() {
        const record = this.model.root;
        if (!record || record.resModel !== "ai.scrape.job") {
            this.stopPolling();
            return;
        }

        const state = record.data.state;
        if (state !== "queued" && state !== "running") {
            this.stopPolling();
            return;
        }
        if (this.pollInterval) {
            return;
        }

        this.pollInterval = setInterval(async () => {
            const currentRecord = this.model.root;
            if (!currentRecord) return;
            try {
                await currentRecord.load();
                this.model.notify();
                const newState = currentRecord.data.state;
                if (newState !== "queued" && newState !== "running") {
                    this.stopPolling();
                }
            } catch (err) {
                console.warn("Scrape job polling error:", err);
            }
        }, 2000);
    }

    stopPolling() {
        if (this.pollInterval) {
            clearInterval(this.pollInterval);
            this.pollInterval = null;
        }
    }
}

export const scrapeJobFormView = {
    ...formView,
    Controller: ScrapeJobFormController,
};

registry.category("views").add("ai_scrape_job_form", scrapeJobFormView);
