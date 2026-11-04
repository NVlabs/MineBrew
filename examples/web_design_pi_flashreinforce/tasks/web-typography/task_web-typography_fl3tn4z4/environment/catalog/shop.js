const basket = [];
document.querySelectorAll('[data-product]').forEach(button => {
  button.addEventListener('click', () => {
    basket.push({name: button.dataset.product, price: Number(button.dataset.price)});
    document.querySelector('#cart-count').textContent = basket.length;
    document.querySelector('#cart-total').textContent = '$' + basket.reduce((sum, item) => sum + item.price, 0).toFixed(2);
    const li = document.createElement('li');
    li.textContent = button.dataset.product + ' — $' + Number(button.dataset.price).toFixed(2);
    document.querySelector('#cart-items').append(li);
    document.querySelector('#checkout').disabled = false;
    document.querySelector('#confirmation').textContent = '';
  });
});
document.querySelector('#checkout').addEventListener('click', () => {
  document.querySelector('#confirmation').textContent = `Your preview has ${basket.length} items. Contact the studio to arrange collection.`;
});
