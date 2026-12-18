export default function HelpHint({ description }: { description?: { id: string; text: string } }) {
  return (
    <>
      <span className="help" aria-hidden="true">ⓘ</span>
      {description && <span id={description.id} hidden>{description.text}</span>}
    </>
  );
}
