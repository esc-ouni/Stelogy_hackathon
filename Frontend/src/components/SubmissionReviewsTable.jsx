import React, { useState } from "react";
import { Link } from "react-router-dom";
import { flexRender, getCoreRowModel, getFilteredRowModel, getPaginationRowModel, useReactTable } from "@tanstack/react-table";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "./ui/table.jsx";
import ApprovalSteps from "./ApprovalSteps.jsx";

export const reviewLabels = {
  pending: "Awaiting review",
  approved: "Approved",
  rejected: "Rejected",
};

const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" });

function missingValue() {
  return (
    <span className="review-table-missing">
      <span aria-hidden="true">—</span>
      <span className="visually-hidden">Not recorded</span>
    </span>
  );
}

function dateCell({ getValue }) {
  const value = getValue();
  return value ? <time dateTime={value}>{dateFormat.format(new Date(value))}</time> : missingValue();
}

function matchesText(row, id, query) {
  return (row.getValue(id) || "").toLocaleLowerCase().includes(query.trim().toLocaleLowerCase());
}

function matchesDateRange(row, id, { from, to }) {
  const date = new Date(row.getValue(id));
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  const localDate = `${date.getFullYear()}-${month}-${day}`;
  return (!from || localDate >= from) && (!to || localDate <= to);
}

const columns = [
  {
    accessorKey: "form_title",
    header: "Form",
    cell: ({ row }) => (
      <div className="review-table-form">
        <Link to={`/reviews/${row.original.submission_id}`}>{row.original.form_title}</Link>
        <small>Version {row.original.form_version}</small>
      </div>
    ),
  },
  {
    accessorKey: "status",
    header: "Status",
    filterFn: "equalsString",
    cell: ({ getValue, row }) => (
      <div className="review-table-status">
        <span className={`status-pill ${getValue()}`}>{reviewLabels[getValue()]}</span>
        <ApprovalSteps review={row.original} />
      </div>
    ),
  },
  { accessorKey: "respondent_name", header: "Filler name", filterFn: matchesText, cell: ({ getValue }) => getValue() || missingValue() },
  { accessorKey: "respondent_email", header: "Email", filterFn: matchesText, cell: ({ getValue }) => getValue() || missingValue() },
  { accessorKey: "respondent_phone", header: "Phone", cell: ({ getValue }) => getValue() || missingValue() },
  { accessorKey: "submitted_at", header: "Submitted", filterFn: matchesDateRange, cell: dateCell },
  { accessorKey: "approved_at", header: "Approved on", cell: dateCell },
];

export default function SubmissionReviewsTable({ data }) {
  const [columnFilters, setColumnFilters] = useState([]);
  const table = useReactTable({
    data,
    columns,
    state: { columnFilters },
    onColumnFiltersChange: setColumnFilters,
    getRowId: (review) => review.submission_id,
    getCoreRowModel: getCoreRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
  });
  const status = table.getColumn("status");
  const name = table.getColumn("respondent_name");
  const email = table.getColumn("respondent_email");
  const submitted = table.getColumn("submitted_at");
  const { from = "", to = "" } = submitted.getFilterValue() ?? {};
  const rows = table.getRowModel().rows;
  const count = table.getFilteredRowModel().rows.length;

  function setDateRange(from, to) {
    submitted.setFilterValue(from || to ? { from, to } : undefined);
  }

  return (
    <section className="review-data-table" aria-label="Submission review queue">
      <div className="review-table-filters">
        <label>
          <span>Status</span>
          <select value={status.getFilterValue() ?? ""} onChange={(event) => status.setFilterValue(event.target.value)}>
            <option value="">All statuses</option>
            {Object.entries(reviewLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <label>
          <span>Filler name</span>
          <input type="search" value={name.getFilterValue() ?? ""} onChange={(event) => name.setFilterValue(event.target.value)} />
        </label>
        <label>
          <span>Email</span>
          <input type="search" value={email.getFilterValue() ?? ""} onChange={(event) => email.setFilterValue(event.target.value)} />
        </label>
        <label>
          <span>Submitted from</span>
          <input type="date" value={from} max={to || undefined} onChange={(event) => setDateRange(event.target.value, to)} />
        </label>
        <label>
          <span>Submitted through</span>
          <input type="date" value={to} min={from || undefined} onChange={(event) => setDateRange(from, event.target.value)} />
        </label>
        <button type="button" className="button button-outline" disabled={!columnFilters.length} onClick={() => table.resetColumnFilters()}>
          Clear filters
        </button>
      </div>

      <Table aria-label="Assigned submissions">
        <TableHeader>
          {table.getHeaderGroups().map((group) => (
            <TableRow key={group.id}>
              {group.headers.map((header) => (
                <TableHead key={header.id}>{flexRender(header.column.columnDef.header, header.getContext())}</TableHead>
              ))}
            </TableRow>
          ))}
        </TableHeader>
        <TableBody>
          {rows.length ? rows.map((row) => (
            <TableRow key={row.id}>
              {row.getVisibleCells().map((cell) => (
                <TableCell key={cell.id}>{flexRender(cell.column.columnDef.cell, cell.getContext())}</TableCell>
              ))}
            </TableRow>
          )) : (
            <TableRow>
              <TableCell colSpan={columns.length} className="review-table-empty">
                {data.length ? "No submissions match your filters." : "No submissions assigned to you."}
              </TableCell>
            </TableRow>
          )}
        </TableBody>
      </Table>

      <div className="review-table-footer">
        <span role="status">{count} of {data.length} {data.length === 1 ? "submission" : "submissions"}</span>
        {table.getPageCount() > 1 && (
          <nav className="review-table-pagination" aria-label="Submission review pages">
            <button type="button" className="button button-outline" disabled={!table.getCanPreviousPage()} onClick={() => table.previousPage()}>Previous</button>
            <span>Page {table.getState().pagination.pageIndex + 1} of {table.getPageCount()}</span>
            <button type="button" className="button button-outline" disabled={!table.getCanNextPage()} onClick={() => table.nextPage()}>Next</button>
          </nav>
        )}
      </div>
    </section>
  );
}
