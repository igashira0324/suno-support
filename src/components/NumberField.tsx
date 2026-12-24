import React, { useEffect, useState } from 'react';

type InputProps = Omit<React.InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange' | 'type'>;

interface NumberFieldProps extends InputProps {
  value: number | null;
  onCommit: (value: number | null) => void;
  /** 空欄を「指定なし」(null) として受け付ける。 */
  allowEmpty?: boolean;
}

/**
 * 数値の入力欄。打っている途中の文字 (空・「-」・範囲外) はこの欄の中だけに置き、正しい数になったときだけ外へ渡す。
 * 値をそのまま Number() で渡す書き方だと、消した瞬間に 0 になったり、2 桁目を打つ前に範囲へ丸められたりする。
 */
const NumberField: React.FC<NumberFieldProps> = ({ value, onCommit, allowEmpty = false, min, max, onBlur, ...rest }) => {
  const [text, setText] = useState(value === null ? '' : String(value));

  useEffect(() => {
    setText((current) => (current.trim() !== '' && Number(current) === value ? current : value === null ? '' : String(value)));
  }, [value]);

  const parse = (raw: string): number | null | undefined => {
    if (raw.trim() === '') return allowEmpty ? null : undefined;
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return undefined;
    if (min !== undefined && parsed < Number(min)) return undefined;
    if (max !== undefined && parsed > Number(max)) return undefined;
    return parsed;
  };

  return (
    <input
      {...rest}
      type="number"
      min={min}
      max={max}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        const parsed = parse(e.target.value);
        if (parsed !== undefined && parsed !== value) onCommit(parsed);
      }}
      onBlur={(e) => {
        const parsed = parse(text);
        if (parsed === undefined) {
          // 範囲外は端へ寄せ、読めない文字は元の値へ戻す
          const raw = Number(text);
          const limited = text.trim() !== '' && Number.isFinite(raw)
            ? Math.min(max === undefined ? raw : Number(max), Math.max(min === undefined ? raw : Number(min), raw))
            : value;
          setText(limited === null ? '' : String(limited));
          if (limited !== value) onCommit(limited);
        }
        onBlur?.(e);
      }}
    />
  );
};

export default NumberField;
