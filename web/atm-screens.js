// Screens of the mock ATM page (atm.html). demo.html links to each one.
// A screen is either drawn from three lines of text, or it is a photo of a real ATM screen.
const ATM_SCREENS = [
  { id: 'card', label: 'Card not read', lines: ['UNABLE TO READ CARD', 'PLEASE CONTACT YOUR BANK', 'PLEASE TAKE YOUR CARD'] },
  { id: 'pin', label: 'PIN not set', lines: ['PIN NOT SET FOR THIS CARD', 'PLEASE GENERATE YOUR PIN', 'TRANSACTION CANCELLED'] },
  { id: 'cash', label: 'Cash not dispensed', lines: ['UNABLE TO DISPENSE CASH', 'TRANSACTION DECLINED', 'PLEASE COLLECT YOUR RECEIPT'] },
  { id: 'retained', label: 'Card kept by ATM', lines: ['YOUR CARD HAS BEEN RETAINED', 'PLEASE CONTACT YOUR BANK', 'CARD KEPT FOR YOUR SECURITY'] },
  { id: 'wrongpin', label: 'Wrong PIN', lines: ['INCORRECT PIN', 'PIN TRIES EXCEEDED', 'PLEASE CONTACT YOUR BANK'] },
  { id: 'offline', label: 'Out of service', lines: ['TEMPORARILY OUT OF SERVICE', 'SORRY FOR THE INCONVENIENCE', 'PLEASE USE ANOTHER ATM'] },
  { id: 'photo-hdfc', label: 'HDFC: chip not read', photo: '/atm/hdfc-chip-not-read.jpg' },
  { id: 'photo-sbi', label: 'SBI: declined', photo: '/atm/sbi-external-decline.jpg' },
  { id: 'photo-retained', label: 'Card retained', photo: '/atm/card-retained.jpg' },
  { id: 'photo-notpermitted', label: 'Not permitted', photo: '/atm/not-permitted.jpg' },
  { id: 'photo-loopback', label: 'SBI: routing loopback', photo: '/atm/sbi-routing-loopback.jpg' },
  { id: 'photo-offline', label: 'Out of service', photo: '/atm/out-of-service.jpg' },
];
