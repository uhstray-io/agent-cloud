# Unit tests for the agent action policy. Run: opa test --bundle /policies -v
# (the deploy playbook runs this inside the container after start).
package agentcloud_test

import rego.v1

import data.agentcloud

# --- Build #1 (netbox-device-add) + skynet orchestration identity (X1) ---

# The logical device-create gate skynet queries (as the infra-agent role).
test_infra_agent_netbox_create_allowed if {
	agentcloud.allow with input as {"agent": "infra-agent", "action": "create", "service": "netbox"}
}

# X1: skynet's own identity may request a (non-destructive) Semaphore run.
test_skynet_run_task_allowed if {
	agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": "Create NetBox Device",
		"human_approved": false,
	}
}

# skynet's other granted (read-only) Semaphore actions are allowed too — deny only
# fires on run_task, so for list_templates/check_task the catalog grant is the whole
# story. Covers all three actions data.json grants skynet, so dropping one regresses red.
test_skynet_list_templates_allowed if {
	agentcloud.allow with input as {"agent": "skynet", "action": "list_templates", "service": "semaphore"}
}

test_skynet_check_task_allowed if {
	agentcloud.allow with input as {"agent": "skynet", "action": "check_task", "service": "semaphore"}
}

# Boundary: skynet's orchestration identity has NO netbox actions — the device
# create is authorized as infra-agent, not skynet (least-privilege, no super-identity).
test_skynet_netbox_create_denied if {
	not agentcloud.allow with input as {"agent": "skynet", "action": "create", "service": "netbox"}
}

# The destructive-template guard generalizes to skynet too.
test_skynet_destructive_run_task_denied if {
	not agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": "Clean Deploy NetBox",
		"human_approved": false,
	}
}

test_destructive_template_allowed_with_approval if {
	agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": "Clean Deploy NetBox",
		"human_approved": true,
	}
}

# ERPNext (financial system-of-record) clean-deploy must be blocked too — the
# prefix rule covers it even though it was once missing from the explicit list.
test_clean_deploy_erpnext_blocked if {
	not agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": "Clean Deploy ERPNext",
		"human_approved": false,
	}
}

# The "(Local)" template-name variant is blocked by the prefix rule as well.
test_clean_deploy_local_variant_blocked if {
	not agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": "Clean Deploy ERPNext (Local)",
		"human_approved": false,
	}
}

# Fail-closed regression: an unapproved run_task with no usable template_name must
# be denied — otherwise it dodges the destructive-name check (undefined for a
# missing/blank name) and could pass `allow`. Covers absent, null, and blank names.
test_run_task_missing_template_name_denied if {
	not agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"human_approved": false,
	}
}

test_run_task_null_template_name_denied if {
	not agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": null,
		"human_approved": false,
	}
}

test_run_task_blank_template_name_denied if {
	not agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": "   ",
		"human_approved": false,
	}
}

test_unknown_agent_denied if {
	not agentcloud.allow with input as {"agent": "rogue-agent", "action": "read", "service": "netbox"}
}

test_known_agent_unknown_action_denied if {
	not agentcloud.allow with input as {"agent": "infra-agent", "action": "delete", "service": "netbox"}
}

# --- Agent launches: production test mail ---

_mail_msg := "a production test mail is sent only from an operator's launch"

_mail_input(v) := {
	"agent": "skynet",
	"action": "run_task",
	"service": "semaphore",
	"template_name": "Create NetBox Device",
	"human_approved": false,
	"settings": {"mail_test_send": v},
}

test_mail_test_send_truthy_denied if {
	every v in ["true", "True", "yes", "1", "on", true, null] {
		d := agentcloud.decision with input as _mail_input(v)
		not d.allowed
		contains(d.reason, _mail_msg)
	}
}

test_mail_test_send_near_miss_denied if {
	every v in [" false", "falsey"] {
		d := agentcloud.decision with input as _mail_input(v)
		not d.allowed
		contains(d.reason, _mail_msg)
	}
}

test_mail_test_send_security_agent_denied if {
	d := agentcloud.decision with input as {
		"agent": "security-agent",
		"service": "semaphore",
		"action": "run_task",
		"template_name": "Deploy Authentik (Dev)",
		"step": "oidc-config",
		"git_branch": "dev",
		"settings": {"mail_test_send": "true"},
	}
	contains(d.reason, _mail_msg)
}

test_mail_test_send_service_agent_denied if {
	d := agentcloud.decision with input as {
		"agent": "service-agent",
		"service": "semaphore",
		"action": "run_task",
		"template_name": "Deploy Plane (Dev)",
		"step": "service-deploy",
		"git_branch": "dev",
		"settings": {"mail_test_send": "true"},
	}
	contains(d.reason, _mail_msg)
}

test_mail_test_send_false_spellings_allowed if {
	every v in ["false", "FALSE", "no", "0", "", "off"] {
		agentcloud.allow with input as _mail_input(v)
	}
}

test_no_settings_mail_rule_silent if {
	agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": "Create NetBox Device",
		"human_approved": false,
	}
}

test_settings_without_mail_key_allowed if {
	agentcloud.allow with input as {
		"agent": "skynet",
		"action": "run_task",
		"service": "semaphore",
		"template_name": "Create NetBox Device",
		"human_approved": false,
		"settings": {"smoke": "1"},
	}
}
