"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Check,
  Copy,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Shield,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { ApiError, urbanixApi } from "@/lib/api";
import { useAuth } from "@/lib/auth-context";
import type { AdminUser } from "@/lib/types";
import { AppShell } from "@/components/layout/AppShell";
import { Badge, statusTone } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Modal } from "@/components/ui/Modal";
import { useToast } from "@/components/ui/Toast";

const KNOWN_PERMISSIONS = [
  "manage_reports",
  "manage_potholes",
  "manage_admins",
  "system_stats",
];

const ROLES = ["admin", "superadmin", "moderator"];

export default function AdminsPage() {
  const { user } = useAuth();
  const { pushToast } = useToast();
  const isSuperadmin = user?.admin_role === "superadmin";

  const [admins, setAdmins] = useState<AdminUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState<"all" | "active" | "inactive">(
    "all"
  );

  // Create modal
  const [createOpen, setCreateOpen] = useState(false);
  const [createUserId, setCreateUserId] = useState("");
  const [createEmail, setCreateEmail] = useState("");
  const [createRole, setCreateRole] = useState("admin");
  const [createPerms, setCreatePerms] = useState<string[]>([
    "manage_reports",
    "manage_potholes",
  ]);
  const [creating, setCreating] = useState(false);

  // Edit modal
  const [editTarget, setEditTarget] = useState<AdminUser | null>(null);
  const [editRole, setEditRole] = useState("admin");
  const [editActive, setEditActive] = useState(true);
  const [editPerms, setEditPerms] = useState<string[]>([]);
  const [saving, setSaving] = useState(false);

  // Delete modal
  const [deleteTarget, setDeleteTarget] = useState<AdminUser | null>(null);
  const [deleting, setDeleting] = useState(false);

  const loadAdmins = useCallback(async () => {
    setLoading(true);
    try {
      const list = await urbanixApi.listAdmins();
      setAdmins(list);
    } catch (err) {
      pushToast({
        type: "error",
        title: "Failed to load admins",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setLoading(false);
    }
  }, [pushToast]);

  useEffect(() => {
    if (!user) return;
    let cancelled = false;
    urbanixApi
      .listAdmins()
      .then((list) => {
        if (!cancelled) setAdmins(list);
      })
      .catch((err) => {
        if (!cancelled) {
          pushToast({
            type: "error",
            title: "Failed to load admins",
            description: err instanceof ApiError ? err.detail : "Request failed",
          });
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [user, pushToast]);

  const filteredAdmins = useMemo(() => {
    const q = search.trim().toLowerCase();
    return admins.filter((a) => {
      if (roleFilter !== "all" && a.role !== roleFilter) return false;
      if (statusFilter === "active" && !a.is_active) return false;
      if (statusFilter === "inactive" && a.is_active) return false;
      if (!q) return true;
      return (
        a.email.toLowerCase().includes(q) ||
        a.user_id.toLowerCase().includes(q) ||
        a.id.toLowerCase().includes(q)
      );
    });
  }, [admins, search, roleFilter, statusFilter]);

  function openEdit(admin: AdminUser) {
    setEditTarget(admin);
    setEditRole(admin.role);
    setEditActive(admin.is_active);
    setEditPerms(admin.permissions ? [...admin.permissions] : []);
  }

  function togglePerm(list: string[], setList: (v: string[]) => void, perm: string) {
    if (list.includes(perm)) {
      setList(list.filter((p) => p !== perm));
    } else {
      setList([...list, perm]);
    }
  }

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    setCreating(true);
    try {
      const created = await urbanixApi.createAdmin({
        user_id: createUserId.trim(),
        email: createEmail.trim(),
        role: createRole,
        permissions: createPerms,
      });
      setAdmins((prev) => [created, ...prev]);
      setCreateOpen(false);
      setCreateUserId("");
      setCreateEmail("");
      pushToast({
        type: "success",
        title: "Admin registered",
        description: `${created.email} added as ${created.role}`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Failed to create admin",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setCreating(false);
    }
  }

  async function handleEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!editTarget) return;
    setSaving(true);
    try {
      const updated = await urbanixApi.updateAdmin(editTarget.id, {
        role: editRole,
        is_active: editActive,
        permissions: editPerms,
      });
      setAdmins((prev) =>
        prev.map((a) => (a.id === updated.id ? updated : a))
      );
      setEditTarget(null);
      pushToast({
        type: "success",
        title: "Administrator updated",
        description: `${updated.email} (${updated.role})`,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Failed to update admin",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    if (!deleteTarget) return;
    setDeleting(true);
    try {
      const res = await urbanixApi.deleteAdmin(deleteTarget.id);
      setAdmins((prev) => prev.filter((a) => a.id !== deleteTarget.id));
      setDeleteTarget(null);
      pushToast({
        type: "success",
        title: "Administrator removed",
        description: res.message,
      });
    } catch (err) {
      pushToast({
        type: "error",
        title: "Failed to delete admin",
        description: err instanceof ApiError ? err.detail : "Request failed",
      });
    } finally {
      setDeleting(false);
    }
  }

  return (
    <AppShell>
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-100">
              Admin Users &amp; RBAC
            </h1>
            <p className="mt-1 text-sm text-slate-400">
              Manage internal <code className="text-slate-300">admin_users</code>{" "}
              mappings, active status, roles, and granular permissions.
            </p>
          </div>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={loadAdmins}
              disabled={loading}
              className="inline-flex items-center gap-2 rounded-xl border border-white/[0.1] bg-white/[0.04] px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:bg-white/[0.08]"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              />
              Refresh
            </button>
            <button
              type="button"
              disabled={!isSuperadmin}
              onClick={() => setCreateOpen(true)}
              title={
                isSuperadmin
                  ? "Register a new administrator"
                  : "Requires superadmin role"
              }
              className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2 text-xs font-semibold text-white shadow-lg shadow-cyan-500/20 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Plus className="h-4 w-4" />
              Register Admin
            </button>
          </div>
        </div>

        {!isSuperadmin && (
          <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/25 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <span>
              You are signed in with role{" "}
              <strong className="font-mono">{user?.admin_role || "admin"}</strong>.
              Viewing admins is permitted, while creating, editing, or deleting
              administrators requires the{" "}
              <strong className="font-mono">superadmin</strong> role.
            </span>
          </div>
        )}

        {/* Search & Filters */}
        <Card>
          <CardBody className="flex flex-wrap items-center justify-between gap-4">
            <div className="relative flex-1 min-w-[220px] max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-500" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search by email or UUID..."
                className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] py-2 pl-9 pr-3.5 text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-500 focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs">
              <div className="flex gap-1.5">
                {["all", ...ROLES].map((r) => (
                  <button
                    key={r}
                    type="button"
                    onClick={() => setRoleFilter(r)}
                    className={`rounded-lg px-2.5 py-1 capitalize transition ${
                      roleFilter === r
                        ? "bg-cyan-500/20 text-cyan-300 border border-cyan-500/35"
                        : "bg-white/[0.04] text-slate-400 border border-white/[0.06] hover:text-slate-200"
                    }`}
                  >
                    {r}
                  </button>
                ))}
              </div>

              <select
                value={statusFilter}
                onChange={(e) =>
                  setStatusFilter(e.target.value as "all" | "active" | "inactive")
                }
                className="rounded-lg border border-white/[0.1] bg-[#090d16] px-2.5 py-1.5 text-slate-200 focus:border-cyan-500 focus:outline-none"
              >
                <option value="all">All statuses</option>
                <option value="active">Active only</option>
                <option value="inactive">Inactive only</option>
              </select>
            </div>
          </CardBody>
        </Card>

        {/* Admins Table */}
        <Card>
          <CardHeader
            title={`Registered Administrators (${filteredAdmins.length})`}
            subtitle="Mapped Supabase Auth UUIDs in admin_users"
            icon={<Shield className="h-4 w-4" />}
          />
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-white/[0.07] bg-white/[0.02] text-slate-400">
                  <th className="px-5 py-3 font-medium">Email</th>
                  <th className="px-4 py-3 font-medium">Supabase User ID</th>
                  <th className="px-4 py-3 font-medium">Role</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Permissions</th>
                  <th className="px-4 py-3 font-medium">Updated</th>
                  <th className="px-5 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/[0.05]">
                {loading ? (
                  Array.from({ length: 4 }).map((_, i) => (
                    <tr key={i}>
                      <td colSpan={7} className="px-5 py-3.5">
                        <div className="h-5 animate-pulse rounded bg-white/[0.05]" />
                      </td>
                    </tr>
                  ))
                ) : filteredAdmins.length === 0 ? (
                  <tr>
                    <td
                      colSpan={7}
                      className="px-5 py-10 text-center text-slate-400"
                    >
                      No administrator accounts match the current filters.
                    </td>
                  </tr>
                ) : (
                  filteredAdmins.map((a) => (
                    <tr key={a.id} className="hover:bg-white/[0.02]">
                      <td className="px-5 py-3.5 font-medium text-slate-100">
                        {a.email}
                        {a.user_id === user?.id && (
                          <span className="ml-2 rounded bg-cyan-500/15 px-1.5 py-0.5 text-[10px] text-cyan-300">
                            You
                          </span>
                        )}
                      </td>
                      <td className="px-4 py-3.5 font-mono text-slate-400">
                        <div className="flex items-center gap-1.5">
                          <span title={a.user_id}>{a.user_id.slice(0, 12)}…</span>
                          <button
                            type="button"
                            onClick={async () => {
                              await navigator.clipboard.writeText(a.user_id);
                              pushToast({
                                type: "info",
                                title: "Copied User UUID",
                                description: a.user_id,
                              });
                            }}
                            className="rounded p-1 text-slate-500 hover:bg-white/[0.06] hover:text-slate-200"
                          >
                            <Copy className="h-3 w-3" />
                          </button>
                        </div>
                      </td>
                      <td className="px-4 py-3.5">
                        <Badge tone={statusTone(a.role)}>{a.role}</Badge>
                      </td>
                      <td className="px-4 py-3.5">
                        <Badge
                          tone={a.is_active ? "emerald" : "rose"}
                          dot
                        >
                          {a.is_active ? "active" : "inactive"}
                        </Badge>
                      </td>
                      <td className="px-4 py-3.5">
                        <div className="flex flex-wrap gap-1">
                          {a.permissions && a.permissions.length > 0 ? (
                            a.permissions.map((perm) => (
                              <span
                                key={perm}
                                className="rounded border border-white/[0.08] bg-white/[0.03] px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                              >
                                {perm}
                              </span>
                            ))
                          ) : (
                            <span className="text-slate-500">None</span>
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-slate-400 whitespace-nowrap">
                        {new Date(a.updated_at).toLocaleDateString()}
                      </td>
                      <td className="px-5 py-3.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          <button
                            type="button"
                            disabled={!isSuperadmin}
                            onClick={() => openEdit(a)}
                            className="rounded-lg border border-white/[0.08] bg-white/[0.03] p-1.5 text-slate-300 hover:bg-white/[0.08] disabled:cursor-not-allowed disabled:opacity-40"
                            title="Edit role / active / permissions"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={!isSuperadmin}
                            onClick={() => setDeleteTarget(a)}
                            className="rounded-lg border border-rose-500/20 bg-rose-500/10 p-1.5 text-rose-300 hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-40"
                            title="Delete administrator"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </Card>
      </div>

      {/* Create Admin Modal */}
      <Modal
        open={createOpen}
        onClose={() => setCreateOpen(false)}
        title="Register New Administrator"
        subtitle="POST /api/v1/admin/admins (Superadmin only)"
      >
        <form onSubmit={handleCreate} className="space-y-4 text-xs">
          <div>
            <label className="mb-1 block font-medium text-slate-300">
              Supabase Auth User UUID
            </label>
            <input
              type="text"
              required
              value={createUserId}
              onChange={(e) => setCreateUserId(e.target.value)}
              placeholder="3fa85f64-5717-4562-b3fc-2c963f66afa6"
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 font-mono text-slate-100 focus:border-cyan-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block font-medium text-slate-300">
              Email Address
            </label>
            <input
              type="email"
              required
              value={createEmail}
              onChange={(e) => setCreateEmail(e.target.value)}
              placeholder="operator@urbanix.gov"
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none"
            />
          </div>
          <div>
            <label className="mb-1 block font-medium text-slate-300">
              Role
            </label>
            <select
              value={createRole}
              onChange={(e) => setCreateRole(e.target.value)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1.5 block font-medium text-slate-300">
              Permissions
            </label>
            <div className="grid grid-cols-2 gap-2">
              {KNOWN_PERMISSIONS.map((perm) => (
                <label
                  key={perm}
                  className="flex cursor-pointer items-center gap-2 rounded-lg border border-white/[0.08] bg-[#090d16] px-3 py-2"
                >
                  <input
                    type="checkbox"
                    checked={createPerms.includes(perm)}
                    onChange={() =>
                      togglePerm(createPerms, setCreatePerms, perm)
                    }
                    className="accent-cyan-500"
                  />
                  <span className="font-mono text-[11px] text-slate-200">
                    {perm}
                  </span>
                </label>
              ))}
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setCreateOpen(false)}
              className="rounded-xl border border-white/[0.1] px-4 py-2 text-slate-300 hover:bg-white/[0.05]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={creating}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2 font-semibold text-white hover:brightness-110 disabled:opacity-50"
            >
              <Check className="h-3.5 w-3.5" />
              {creating ? "Registering..." : "Create Admin"}
            </button>
          </div>
        </form>
      </Modal>

      {/* Edit Admin Modal */}
      <Modal
        open={Boolean(editTarget)}
        onClose={() => setEditTarget(null)}
        title="Edit Administrator"
        subtitle={editTarget?.email}
      >
        <form onSubmit={handleEdit} className="space-y-4 text-xs">
          <div>
            <label className="mb-1 block font-medium text-slate-300">
              Role
            </label>
            <select
              value={editRole}
              onChange={(e) => setEditRole(e.target.value)}
              className="w-full rounded-xl border border-white/[0.1] bg-[#090d16] px-3 py-2 text-slate-100 focus:border-cyan-500 focus:outline-none"
            >
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </div>

          <label className="flex cursor-pointer items-center justify-between rounded-xl border border-white/[0.08] bg-[#090d16] px-3.5 py-2.5">
            <span className="font-medium text-slate-200">
              Account Active Status
            </span>
            <input
              type="checkbox"
              checked={editActive}
              onChange={(e) => setEditActive(e.target.checked)}
              className="h-4 w-4 accent-cyan-500"
            />
          </label>

          <div>
            <label className="mb-1.5 block font-medium text-slate-300">
              Granular Permissions
            </label>
            <div className="grid grid-cols-2 gap-2">
              {KNOWN_PERMISSIONS.map((perm) => (
                <label
                  key={perm}
                  className="flex cursor-pointer items-center gap-2 rounded-lg border border-white/[0.08] bg-[#090d16] px-3 py-2"
                >
                  <input
                    type="checkbox"
                    checked={editPerms.includes(perm)}
                    onChange={() => togglePerm(editPerms, setEditPerms, perm)}
                    className="accent-cyan-500"
                  />
                  <span className="font-mono text-[11px] text-slate-200">
                    {perm}
                  </span>
                </label>
              ))}
            </div>
          </div>

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setEditTarget(null)}
              className="rounded-xl border border-white/[0.1] px-4 py-2 text-slate-300 hover:bg-white/[0.05]"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 px-4 py-2 font-semibold text-white hover:brightness-110 disabled:opacity-50"
            >
              <Check className="h-3.5 w-3.5" />
              {saving ? "Saving..." : "Save Changes"}
            </button>
          </div>
        </form>
      </Modal>

      {/* Delete Confirm Modal */}
      <Modal
        open={Boolean(deleteTarget)}
        onClose={() => setDeleteTarget(null)}
        title="Delete Administrator"
        subtitle="DELETE /api/v1/admin/admins/{admin_id}"
      >
        <div className="space-y-4 text-xs">
          <div className="flex items-start gap-2.5 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-rose-200">
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
            <div>
              <p className="font-semibold">
                Revoke administrative privileges for {deleteTarget?.email}?
              </p>
              <p className="mt-1 opacity-85">
                This permanently removes the record from{" "}
                <code className="font-mono">admin_users</code>.
              </p>
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDeleteTarget(null)}
              className="rounded-xl border border-white/[0.1] px-4 py-2 text-slate-300 hover:bg-white/[0.05]"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={deleting}
              onClick={handleDelete}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2 font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
            >
              <Trash2 className="h-3.5 w-3.5" />
              {deleting ? "Deleting..." : "Confirm Delete"}
            </button>
          </div>
        </div>
      </Modal>
    </AppShell>
  );
}
