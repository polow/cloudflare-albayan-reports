const LotNumberLink = ({ lotNumber }) => {
  if (!lotNumber) return <p style={{ color: '#888' }}>No lot number</p>;

  return (
    <a
      href={lotNumber}
      target="_blank"
      rel="noopener noreferrer"
      style={{
        display: 'inline-block',
        marginTop: '8px',
        backgroundColor: '#e3f2fd',
        color: '#0d47a1',
        fontWeight: '600',
        borderRadius: '6px',
        padding: '6px 12px',
        border: '1px solid #90caf9',
        textDecoration: 'none',
        wordBreak: 'break-all',
      }}
    >
      View Lot
    </a>
  );
};

export default LotNumberLink;