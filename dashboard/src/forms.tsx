import React, { useState, KeyboardEvent } from "react"
import { IconClose, IconPlus } from "./icons"

export function Field(props: { label: string; hint?: string; children: React.ReactNode; className?: string }): JSX.Element {
  return (
    <div className={`flex flex-col gap-1.5 ${props.className ?? ""}`}>
      <span className="text-xs font-bold uppercase tracking-wider text-black select-none">
        {props.label}
      </span>
      {props.children}
      {props.hint && (
        <span className="text-xs text-zinc-700 font-medium leading-relaxed">
          {props.hint}
        </span>
      )}
    </div>
  )
}

export function Text(props: {
  value: string
  onChange: (v: string) => void
  placeholder?: string
  mono?: boolean
  className?: string
}): JSX.Element {
  return (
    <input
      className={`w-full bg-white border-2 border-black rounded-lg px-3.5 py-2 text-sm text-black placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-black font-medium transition-all ${
        props.mono ? "font-mono text-xs" : ""
      } ${props.className ?? ""}`}
      value={props.value}
      placeholder={props.placeholder}
      spellCheck={false}
      onChange={(e) => props.onChange(e.target.value)}
    />
  )
}

export function Num(props: {
  value: number
  onChange: (v: number) => void
  step?: number
  min?: number
  className?: string
}): JSX.Element {
  return (
    <input
      className={`w-full bg-white border-2 border-black rounded-lg px-3.5 py-2 text-sm text-black focus:outline-none focus:ring-2 focus:ring-black font-mono font-bold transition-all ${
        props.className ?? ""
      }`}
      type="number"
      value={Number.isFinite(props.value) ? props.value : ""}
      step={props.step ?? 1}
      min={props.min}
      onChange={(e) => {
        const n = Number(e.target.value)
        props.onChange(Number.isFinite(n) ? n : 0)
      }}
    />
  )
}

export function Sel(props: {
  value: string
  onChange: (v: string) => void
  options: [string, string][]
  className?: string
}): JSX.Element {
  return (
    <select
      className={`w-full bg-white border-2 border-black rounded-lg px-3.5 py-2 text-sm text-black focus:outline-none focus:ring-2 focus:ring-black font-bold transition-all cursor-pointer ${
        props.className ?? ""
      }`}
      value={props.value}
      onChange={(e) => props.onChange(e.target.value)}
    >
      {props.options.map(([v, l]) => (
        <option key={v} value={v} className="bg-white text-black font-medium">
          {l}
        </option>
      ))}
    </select>
  )
}

export function Toggle(props: { on: boolean; onChange: (v: boolean) => void }): JSX.Element {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={props.on}
      onClick={() => props.onChange(!props.on)}
      className={`inline-flex items-center gap-3 px-3.5 py-1.5 rounded-lg border-2 border-black font-bold transition-all ${
        props.on
          ? "bg-black text-white"
          : "bg-white text-black"
      }`}
    >
      <span
        className={`w-3.5 h-3.5 rounded-full border border-black transition-transform ${
          props.on ? "bg-white" : "bg-black"
        }`}
      />
      <span className="font-mono text-xs font-bold tracking-wider">{props.on ? "ON" : "OFF"}</span>
    </button>
  )
}

export function Key(props: {
  value: string
  onChange: (v: string) => void
  placeholder?: string
  set: boolean
  onClear: () => void
}): JSX.Element {
  const [show, setShow] = useState(false)
  return (
    <div className="flex items-center gap-2 w-full">
      <input
        className="flex-1 bg-white border-2 border-black rounded-lg px-3.5 py-2 text-sm font-mono text-black placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-black transition-all"
        type={show ? "text" : "password"}
        value={props.value}
        placeholder={props.placeholder ?? (props.set ? "•••••••• (leave empty to keep)" : "api key")}
        spellCheck={false}
        onChange={(e) => props.onChange(e.target.value)}
      />
      <button
        type="button"
        className="px-3 py-2 text-xs font-bold rounded-lg border-2 border-black bg-white hover:bg-black hover:text-white text-black transition-colors"
        onClick={() => setShow(!show)}
      >
        {show ? "HIDE" : "SHOW"}
      </button>
      {props.set && (
        <button
          type="button"
          className="px-3 py-2 text-xs font-bold rounded-lg border-2 border-black bg-black text-white hover:bg-zinc-800 transition-colors"
          onClick={props.onClear}
        >
          CLEAR
        </button>
      )}
    </div>
  )
}

export function TagInput(props: {
  tags: string[]
  onChange: (tags: string[]) => void
  placeholder?: string
  mono?: boolean
  className?: string
}): JSX.Element {
  const [inputVal, setInputVal] = useState("")

  const addTag = (val: string) => {
    const trimmed = val.trim().replace(/^,+|,+$/g, "")
    if (trimmed && !props.tags.includes(trimmed)) {
      props.onChange([...props.tags, trimmed])
      setInputVal("")
    }
  }

  const handleKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault()
      addTag(inputVal)
    } else if (e.key === "Backspace" && !inputVal && props.tags.length > 0) {
      props.onChange(props.tags.slice(0, -1))
    }
  }

  const removeTag = (idxToRemove: number) => {
    props.onChange(props.tags.filter((_, idx) => idx !== idxToRemove))
  }

  return (
    <div
      className={`w-full bg-white border-2 border-black rounded-lg p-2 flex flex-wrap items-center gap-1.5 focus-within:ring-2 focus-within:ring-black transition-all min-h-[42px] ${
        props.className ?? ""
      }`}
    >
      {props.tags.map((tag, idx) => (
        <span
          key={idx}
          className="bg-black text-white border border-black rounded-md px-2.5 py-1 text-xs font-mono flex items-center gap-1.5 animate-fade-in select-none"
        >
          <span>{tag}</span>
          <button
            type="button"
            className="hover:bg-zinc-800 rounded p-0.5 transition-colors text-white"
            onClick={() => removeTag(idx)}
            aria-label={`Remove tag ${tag}`}
          >
            <IconClose size={12} strokeWidth={2.5} />
          </button>
        </span>
      ))}
      <input
        className={`flex-1 min-w-[120px] bg-transparent border-none outline-none text-sm text-black placeholder:text-zinc-500 font-medium px-1.5 py-0.5 ${
          props.mono ? "font-mono text-xs" : ""
        }`}
        value={inputVal}
        placeholder={props.tags.length === 0 ? props.placeholder ?? "Type tag and press Enter…" : "Add tag…"}
        spellCheck={false}
        onChange={(e) => setInputVal(e.target.value)}
        onKeyDown={handleKeyDown}
        onBlur={() => {
          if (inputVal.trim()) addTag(inputVal)
        }}
      />
    </div>
  )
}

export function TagInputString(props: {
  value: string
  onChange: (v: string) => void
  delimiter?: string | RegExp
  joiner?: string
  placeholder?: string
  mono?: boolean
}): JSX.Element {
  const delimiter = props.delimiter ?? /\r?\n|,/
  const joiner = props.joiner ?? "\n"

  const tags = props.value
    ? props.value.split(delimiter).map((s) => s.trim()).filter(Boolean)
    : []

  const handleTagsChange = (newTags: string[]) => {
    props.onChange(newTags.join(joiner))
  }

  return (
    <TagInput
      tags={tags}
      onChange={handleTagsChange}
      placeholder={props.placeholder}
      mono={props.mono}
    />
  )
}

export const TextArea = TagInputString

export function PrimaryButton(props: {
  disabled?: boolean
  busy?: boolean
  onClick?: () => void
  children: React.ReactNode
  className?: string
}): JSX.Element {
  return (
    <button
      type="button"
      disabled={props.disabled || props.busy}
      onClick={props.onClick}
      className={`bg-black hover:bg-zinc-800 active:scale-95 text-white font-bold px-4 py-2 rounded-lg border-2 border-black shadow-xs hover:scale-105 transition-all duration-150 flex items-center justify-center gap-2 text-sm disabled:opacity-50 disabled:pointer-events-none ${
        props.className ?? ""
      }`}
    >
      {props.children}
    </button>
  )
}

export function SecondaryButton(props: {
  disabled?: boolean
  onClick?: () => void
  children: React.ReactNode
  className?: string
}): JSX.Element {
  return (
    <button
      type="button"
      disabled={props.disabled}
      onClick={props.onClick}
      className={`border-2 border-dashed border-black text-black hover:bg-black hover:text-white px-3.5 py-2 rounded-lg text-sm font-bold transition-all flex items-center gap-1.5 disabled:opacity-40 disabled:pointer-events-none ${
        props.className ?? ""
      }`}
    >
      <IconPlus size={14} />
      {props.children}
    </button>
  )
}

export function Section(props: {
  id?: string
  title: string
  note?: string
  readOnly: boolean
  children: React.ReactNode
  actions?: React.ReactNode
  msg?: { kind: "ok" | "err"; text: string } | null
  live?: string
}): JSX.Element {
  return (
    <section
      id={props.id}
      className="bg-white rounded-xl shadow-xs border-2 border-black p-6 md:p-8 space-y-6 animate-fade-in text-black"
    >
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 pb-4 border-b-2 border-black">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-lg font-bold tracking-tight text-black">
              {props.title}
            </h2>
            {props.live && (
              <span className="px-2.5 py-0.5 rounded-full text-xs font-mono font-bold bg-black text-white border border-black">
                {props.live}
              </span>
            )}
            {props.readOnly && (
              <span className="px-2.5 py-0.5 rounded-full text-xs font-mono font-bold bg-white text-black border border-black">
                READ-ONLY
              </span>
            )}
          </div>
          {props.note && (
            <p className="text-sm text-zinc-700 mt-1 max-w-2xl font-medium leading-relaxed">
              {props.note}
            </p>
          )}
        </div>
        {props.actions && <div className="flex items-center gap-3 flex-wrap">{props.actions}</div>}
      </div>

      <div className="space-y-6">{props.children}</div>

      {props.msg && (
        <div
          className="px-4 py-2.5 rounded-lg text-xs font-mono font-bold border-2 border-black bg-black text-white flex items-center gap-2"
        >
          {props.msg.text}
        </div>
      )}
    </section>
  )
}

export function SaveBtn(props: { readonly: boolean; busy: boolean; onClick: () => void; label?: string }): JSX.Element {
  if (props.readonly) {
    return <span className="text-xs font-mono text-black font-bold">READ-ONLY MODE</span>
  }
  return (
    <PrimaryButton busy={props.busy} onClick={props.onClick}>
      {props.busy ? "Saving…" : (props.label ?? "Save & Apply")}
    </PrimaryButton>
  )
}

export const csv = (s: string): string[] => s.split(",").map((x) => x.trim()).filter(Boolean)
export const joinCsv = (xs: string[] | undefined): string => (xs ?? []).join(", ")