(function () {
  "use strict";

  var POLL_INTERVAL_MS = 1000;
  var POLL_LIMIT_MS = 60000;

  function readCsrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") || "" : "";
  }

  var csrfToken = readCsrfToken();

  function sleep(ms) {
    return new Promise(function (resolve) {
      window.setTimeout(resolve, ms);
    });
  }

  function setJobStatus(container, text) {
    var statusEl = container.querySelector("[data-job-status]");
    if (statusEl) {
      statusEl.textContent = text;
    }
  }

  function pollJob(container) {
    var jobId = container.getAttribute("data-job-id");
    if (!jobId || !/^job_[0-9a-f]{12}$/.test(jobId)) {
      return;
    }

    var startedAt = Date.now();
    var endpoint = "/api/v1/jobs/" + encodeURIComponent(jobId);
    var labels = {
      queued: "Queued",
      running: "Running",
      succeeded: "Succeeded",
      failed: "Failed"
    };

    function finishWithReload(message) {
      if (message) {
        setJobStatus(container, message);
      }
      window.location.reload();
    }

    function poll() {
      if (Date.now() - startedAt >= POLL_LIMIT_MS) {
        finishWithReload("Still working. Reloading for the latest state…");
        return;
      }

      window.fetch(endpoint, {
        method: "GET",
        credentials: "same-origin",
        redirect: "error",
        headers: {
          "Accept": "application/json",
          "X-WADLA-CSRF": csrfToken
        }
      }).then(function (response) {
        if (!response.ok) {
          throw new Error("job_request_failed");
        }
        return response.json();
      }).then(function (job) {
        var status = job && typeof job.status === "string" ? job.status : "unknown";
        var label = Object.prototype.hasOwnProperty.call(labels, status) ? labels[status] : "Checking";
        if (status === "succeeded" || status === "failed") {
          finishWithReload(label);
          return;
        }
        setJobStatus(container, label);
        return sleep(POLL_INTERVAL_MS).then(poll);
      }).catch(function () {
        setJobStatus(container, "Temporary connection issue. Checking again…");
        return sleep(POLL_INTERVAL_MS).then(poll);
      });
    }

    window.setTimeout(poll, POLL_INTERVAL_MS);
  }

  function initJobPoller() {
    var container = document.querySelector("[data-job-id]");
    if (container) {
      pollJob(container);
    }
  }

  function initManualFactHelper() {
    var fieldSelect = document.querySelector("[data-fact-field]");
    var hint = document.querySelector("[data-fact-hint]");
    var datalist = document.getElementById("fact-value-options");
    if (!fieldSelect || !hint) {
      return;
    }

    function updateHint() {
      var option = fieldSelect.options[fieldSelect.selectedIndex];
      if (!option) {
        return;
      }
      var valueType = option.getAttribute("data-value-type") || "";
      var unit = option.getAttribute("data-unit") || "";
      var enumRaw = option.getAttribute("data-enum") || "";
      var minValue = option.getAttribute("data-min") || "";
      var maxValue = option.getAttribute("data-max") || "";
      var parts = [];

      if (valueType) {
        parts.push("Type: " + valueType);
      }
      if (unit) {
        parts.push("Unit: " + unit);
      }
      if (minValue || maxValue) {
        parts.push("Range: " + (minValue || "?") + " to " + (maxValue || "?"));
      }

      var tokens = [];
      if (valueType === "boolean") {
        tokens = ["true", "false"];
        parts.push("Allowed: true, false");
      } else if (enumRaw) {
        tokens = enumRaw.split(",");
        parts.push("Allowed: " + tokens.join(", "));
      }
      parts.push("Invalid values are rejected.");
      hint.textContent = parts.join(" · ");

      if (datalist) {
        while (datalist.firstChild) {
          datalist.removeChild(datalist.firstChild);
        }
        tokens.forEach(function (token) {
          if (!token) {
            return;
          }
          var opt = document.createElement("option");
          opt.value = token;
          datalist.appendChild(opt);
        });
      }
    }

    fieldSelect.addEventListener("change", updateHint);
    updateHint();
  }

  function init() {
    initJobPoller();
    initManualFactHelper();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
