import React from "react";

export function Table(props) {
  return (
    <div data-slot="table-container" role="region" aria-label="Scrollable table" tabIndex={0}>
      <table data-slot="table" {...props} />
    </div>
  );
}

export function TableHeader(props) {
  return <thead data-slot="table-header" {...props} />;
}

export function TableBody(props) {
  return <tbody data-slot="table-body" {...props} />;
}

export function TableRow(props) {
  return <tr data-slot="table-row" {...props} />;
}

export function TableHead(props) {
  return <th data-slot="table-head" scope="col" {...props} />;
}

export function TableCell(props) {
  return <td data-slot="table-cell" {...props} />;
}
