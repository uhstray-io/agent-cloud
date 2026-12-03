# The zone's mail DNS records (MX, TXT, CNAME), adopted from the live zone.
#
# Each record already exists in Cloudflare, so it is brought under OpenTofu by an import block.
# OpenTofu 1.11.0 refuses `import { for_each = ... }` over anything derived from a variable (the
# keys are "known only after apply", even for an empty map), so the import blocks cannot live
# here. The apply playbook (platform/playbooks/apply-cloudflare-tofu.yml) looks up each declared
# record's id at run time and writes a gitignored mail-imports.tf of literal import blocks next to
# this file, then removes it when the run ends.
#
# The values come from the inventory var cloudflare_mail_dns_records (site-config), passed in as
# TF_VAR_mail_dns_records. Nothing here holds a host name, an address or a record id.
#
# prevent_destroy makes any plan that would destroy or replace a mail record fail, including a key
# removed from the map or the map emptied. Its ceiling: deleting this resource block (or this
# file) removes the protection along with the resource, so that change needs its own review.

variable "mail_dns_records" {
  type = map(object({
    type            = string
    name            = string
    content         = string
    ttl             = number
    priority        = optional(number)
    comment         = optional(string)
    private_routing = optional(bool)
  }))
  description = "The zone's mail DNS records, keyed by a stable lowercase name (TF_VAR_mail_dns_records; from site-config)."
  default     = {}

  validation {
    condition     = alltrue([for k in keys(var.mail_dns_records) : can(regex("^[a-z0-9][a-z0-9_-]*$", k))])
    error_message = "Every mail_dns_records key must match ^[a-z0-9][a-z0-9_-]*$."
  }

  validation {
    condition     = alltrue([for r in values(var.mail_dns_records) : contains(["MX", "TXT", "CNAME"], r.type)])
    error_message = "Every mail_dns_records type must be MX, TXT or CNAME."
  }

  validation {
    condition     = alltrue([for r in values(var.mail_dns_records) : (r.priority != null) == (r.type == "MX")])
    error_message = "A mail_dns_records entry has a priority if and only if its type is MX."
  }
}

resource "cloudflare_dns_record" "mail" {
  for_each = var.mail_dns_records

  zone_id         = var.zone_id
  name            = each.value.name
  type            = each.value.type
  content         = each.value.content
  ttl             = each.value.ttl
  priority        = each.value.priority
  comment         = each.value.comment
  private_routing = each.value.private_routing
  proxied         = false

  lifecycle {
    prevent_destroy = true
  }
}
